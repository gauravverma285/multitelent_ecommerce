"""Management commands: tenant bootstrap, platform admin, catalogs, keys, dev seed."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command

from apps.accounts.models import PrincipalType, User
from apps.rbac.models import Permission, Role, UserRole
from apps.tenancy.models import Tenant, TenantDomain
from core.tenant_context import platform_context, rls_bypass, tenant_context

from .conftest import PASSWORD

pytestmark = pytest.mark.django_db


def _run(*args: str, **kwargs: object) -> str:
    out = StringIO()
    call_command(*args, stdout=out, **kwargs)
    return out.getvalue()


def test_create_tenant_command(monkeypatch) -> None:
    monkeypatch.setenv("TENANT_OWNER_PASSWORD", PASSWORD)
    output = _run(
        "create_tenant", "--slug", "acme", "--name", "Acme", "--owner-email", "boss@acme.test"
    )
    assert "acme.localhost" in output
    tenant = Tenant.objects.get(slug="acme")
    assert tenant.is_active
    assert TenantDomain.objects.filter(tenant=tenant, is_primary=True).exists()
    with tenant_context(tenant):
        owner = User.objects.get(email="boss@acme.test")
        assert owner.principal_type == PrincipalType.TENANT_STAFF
        assert UserRole.objects.filter(user=owner, role__slug="owner").exists()


def test_create_tenant_command_pending_and_validation(monkeypatch) -> None:
    monkeypatch.setenv("TENANT_OWNER_PASSWORD", PASSWORD)
    _run(
        "create_tenant",
        "--slug",
        "later",
        "--name",
        "Later",
        "--owner-email",
        "x@later.test",
        "--pending",
    )
    assert Tenant.objects.get(slug="later").status == Tenant.Status.PENDING
    with pytest.raises(CommandError):
        _run("create_tenant", "--slug", "admin", "--name", "X", "--owner-email", "x@x.test")


def test_create_tenant_rejects_weak_owner_password(monkeypatch) -> None:
    monkeypatch.setenv("TENANT_OWNER_PASSWORD", "123")
    with pytest.raises(CommandError):
        _run("create_tenant", "--slug", "weak", "--name", "W", "--owner-email", "w@w.test")
    assert not Tenant.objects.filter(slug="weak").exists()  # transaction rolled back


def test_create_platform_admin_command(monkeypatch) -> None:
    monkeypatch.setenv("PLATFORM_ADMIN_PASSWORD", PASSWORD)
    _run("create_platform_admin", "--email", "Ops@Platform.test")
    with platform_context():
        user = User.objects.get(email="ops@platform.test")
        assert user.tenant_id is None
        assert UserRole.objects.filter(user=user, role__slug="platform-owner").exists()
    with pytest.raises(CommandError):
        _run("create_platform_admin", "--email", "ops@platform.test")


def test_create_platform_admin_rejects_weak_password(monkeypatch) -> None:
    monkeypatch.setenv("PLATFORM_ADMIN_PASSWORD", "password")
    with pytest.raises(CommandError):
        _run("create_platform_admin", "--email", "weak@platform.test")


def test_sync_catalogs_is_idempotent() -> None:
    first = _run("sync_catalogs")
    second = _run("sync_catalogs")
    assert "'created': 0" in second and "'deactivated': 0" in second
    assert first  # prints a summary
    with rls_bypass():
        assert Permission.objects.filter(is_active=True).exists()


def test_generate_jwt_keys(tmp_path: Path) -> None:
    key = tmp_path / "jwt.pem"
    _run("generate_jwt_keys", "--path", str(key))
    assert key.read_text().startswith("-----BEGIN PRIVATE KEY-----")
    assert key.with_suffix(".pub.pem").exists()
    with pytest.raises(CommandError):
        _run("generate_jwt_keys", "--path", str(key))  # refuses to overwrite
    _run("generate_jwt_keys", "--path", str(key), "--force")


def test_seed_dev_refuses_without_debug(settings) -> None:
    settings.DEBUG = False
    with pytest.raises(CommandError):
        _run("seed_dev")


def test_seed_dev_creates_demo_data_and_is_rerunnable(settings, monkeypatch) -> None:
    settings.DEBUG = True
    monkeypatch.setenv("SEED_PASSWORD", PASSWORD)
    _run("seed_dev")
    _run("seed_dev")  # second run must not fail or duplicate
    assert set(Tenant.objects.values_list("slug", flat=True)) >= {"demo", "other"}
    with platform_context():
        assert User.objects.filter(email="admin@platform.test").count() == 1
    with rls_bypass():
        assert Role.objects.filter(slug="owner", is_system=True).count() == 2
