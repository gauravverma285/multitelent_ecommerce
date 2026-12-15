"""Phase 16: encryption keys can be rotated without losing stored secrets."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from django.core.management import CommandError, call_command

from apps.accounts import mfa
from apps.accounts.models import User
from apps.notifications import mail
from apps.notifications.models import StoreEmailSettings
from apps.payments import services as payments
from apps.platform_ops.management.commands.rotate_encryption_keys import rotate
from core.tenant_context import rls_bypass, tenant_context

pytestmark = pytest.mark.django_db

OLD = Fernet.generate_key().decode()
NEW = Fernet.generate_key().decode()
NAMES = ("PAYMENT", "MFA", "EMAIL")


def _keys(settings, current: str, old: list[str]) -> None:
    for name in NAMES:
        setattr(settings, f"{name}_ENCRYPTION_KEY", current)
        setattr(settings, f"{name}_ENCRYPTION_OLD_KEYS", old)


def _seed(tenant_a, tenant_b) -> None:
    for created, label in ((tenant_a, "a"), (tenant_b, "b")):
        with tenant_context(created.tenant):
            s = payments.settings_for_tenant()
            s.razorpay_key_secret_enc = payments.encrypt(f"rzp-secret-{label}")
            s.save()
            StoreEmailSettings.objects.create(password_enc=mail._encrypt(f"smtp-{label}"))
    with rls_bypass():
        User.unscoped.filter(pk=tenant_a.owner.pk).update(mfa_secret=mfa._encrypt("TOTPSECRET"))


def _read_all(tenant_a, tenant_b) -> dict[str, str]:
    out = {}
    for created, label in ((tenant_a, "a"), (tenant_b, "b")):
        with tenant_context(created.tenant):
            rzp = payments.settings_for_tenant().razorpay_key_secret_enc
            out[f"rzp-{label}"] = payments.decrypt(rzp)
            out[f"smtp-{label}"] = mail._decrypt(StoreEmailSettings.objects.get().password_enc)
    with rls_bypass():
        out["mfa"] = mfa._decrypt(User.unscoped.get(pk=tenant_a.owner.pk).mfa_secret)
    return out


EXPECTED = {
    "rzp-a": "rzp-secret-a",
    "rzp-b": "rzp-secret-b",
    "smtp-a": "smtp-a",
    "smtp-b": "smtp-b",
    "mfa": "TOTPSECRET",
}


def test_old_key_still_decrypts_after_key_change(settings, tenant_a, tenant_b):
    _keys(settings, OLD, [])
    _seed(tenant_a, tenant_b)
    _keys(settings, NEW, [OLD])
    assert _read_all(tenant_a, tenant_b) == EXPECTED


def test_rotation_reencrypts_everything_with_the_new_key(settings, tenant_a, tenant_b):
    _keys(settings, OLD, [])
    _seed(tenant_a, tenant_b)
    _keys(settings, NEW, [OLD])
    result = rotate()
    assert result["payments.PaymentSettings.razorpay_key_secret_enc"].rotated == 2
    assert result["notifications.StoreEmailSettings.password_enc"].rotated == 2
    assert result["accounts.User.mfa_secret"].rotated >= 1
    assert all(c.unreadable == 0 for c in result.values())
    # The old key is gone: everything is still readable with the new key alone.
    _keys(settings, NEW, [])
    assert _read_all(tenant_a, tenant_b) == EXPECTED


def test_dry_run_changes_nothing(settings, tenant_a, tenant_b):
    _keys(settings, OLD, [])
    _seed(tenant_a, tenant_b)
    _keys(settings, NEW, [OLD])
    call_command("rotate_encryption_keys", "--dry-run")
    _keys(settings, NEW, [])
    with tenant_context(tenant_a.tenant), pytest.raises(payments.PaymentError):
        payments.decrypt(payments.settings_for_tenant().razorpay_key_secret_enc)


def test_unknown_key_is_reported_not_destroyed(settings, tenant_a, tenant_b):
    _keys(settings, OLD, [])
    _seed(tenant_a, tenant_b)
    _keys(settings, NEW, [])  # the old key was not kept: values cannot be read
    with pytest.raises(CommandError, match="cannot be decrypted"):
        call_command("rotate_encryption_keys")
    # Nothing was overwritten: adding the old key back recovers every value.
    _keys(settings, NEW, [OLD])
    assert _read_all(tenant_a, tenant_b) == EXPECTED
