"""Payment settings, secret handling and gateway selection."""

from __future__ import annotations

import hashlib
import hmac
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from cryptography.fernet import InvalidToken, MultiFernet
from django.conf import settings
from django.db import transaction

from apps.accounts.models import User
from apps.audit import services as audit
from apps.payments.gateway import Gateway, RazorpayGateway, SimulatedGateway, simulator_enabled
from apps.payments.models import Payment, PaymentSettings
from core import crypto
from core.tenant_context import require_tenant_id

KEY_ID = re.compile(r"^rzp_(test|live)_[A-Za-z0-9]{6,40}$")


class PaymentError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def _fernet() -> MultiFernet:
    return crypto.fernet("payment")


def encrypt(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def decrypt(token: str) -> str:
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise PaymentError(
            "secret_unreadable", "Payment credentials cannot be read. Enter them again.", 409
        ) from exc


def settings_for_tenant() -> PaymentSettings:
    obj = PaymentSettings.objects.first()
    if obj is None:
        PaymentSettings.objects.bulk_create(
            [PaymentSettings(tenant_id=require_tenant_id())], ignore_conflicts=True
        )
        obj = PaymentSettings.objects.get()
    return obj


def public_settings(s: PaymentSettings) -> dict[str, Any]:
    """What the admin API may show: never a secret, only whether one is configured."""
    return {
        "razorpay_enabled": s.razorpay_enabled,
        "razorpay_key_id": s.razorpay_key_id,
        "razorpay_key_secret_set": bool(s.razorpay_key_secret_enc),
        "razorpay_webhook_secret_set": bool(s.razorpay_webhook_secret_enc),
        "cod_enabled": s.cod_enabled,
        "cod_max_amount": s.cod_max_amount,
        "simulator": simulator_enabled(),
        **_go_live(s),
    }


def _go_live(s: PaymentSettings) -> dict[str, Any]:
    from apps.payments.recon import checklist, key_mode

    return {
        "key_mode": key_mode(s.razorpay_key_id),
        "webhook_path": "/api/v1/store/payments/razorpay/webhook",
        "last_webhook_at": s.last_webhook_at,
        "last_webhook_event": s.last_webhook_event,
        "live_payment_at": s.live_payment_at,
        "checklist": checklist(s),
    }


@transaction.atomic
def update_settings(actor: User, data: dict[str, Any]) -> PaymentSettings:
    s = settings_for_tenant()
    errors: dict[str, str] = {}
    changed: list[str] = []
    if "razorpay_key_id" in data:
        key_id = (data["razorpay_key_id"] or "").strip()
        if key_id and not KEY_ID.match(key_id):
            errors["razorpay_key_id"] = "Use the key id from Razorpay (rzp_test_… or rzp_live_…)."
        s.razorpay_key_id = key_id
        changed.append("razorpay_key_id")
    for field, attr in (
        ("razorpay_key_secret", "razorpay_key_secret_enc"),
        ("razorpay_webhook_secret", "razorpay_webhook_secret_enc"),
    ):
        if field in data and data[field] is not None:
            value = str(data[field]).strip()
            if value and not 8 <= len(value) <= 128:
                errors[field] = "That does not look like a Razorpay secret."
            setattr(s, attr, encrypt(value) if value else "")
            changed.append(field)
    if "cod_enabled" in data:
        s.cod_enabled = bool(data["cod_enabled"])
    if "cod_max_amount" in data:
        raw = data["cod_max_amount"]
        if raw in (None, ""):
            s.cod_max_amount = None
        else:
            try:
                amount = Decimal(str(raw))
                if not amount.is_finite() or amount <= 0:
                    raise InvalidOperation
                s.cod_max_amount = amount.quantize(Decimal("0.01"))
            except InvalidOperation:
                errors["cod_max_amount"] = "Use a positive amount."
    if "razorpay_enabled" in data:
        s.razorpay_enabled = bool(data["razorpay_enabled"])
    if s.razorpay_enabled and not (s.razorpay_key_id and s.razorpay_key_secret_enc):
        errors.setdefault("razorpay_enabled", "Enter the Razorpay key id and key secret first.")
    if errors:
        raise PaymentError("invalid", "Please fix the highlighted fields.", 400, errors)
    s.save()
    # Secrets are never written to the audit log, only which fields changed.
    audit.record("payments.settings_updated", actor=actor, target=s, changes={"fields": changed})
    return s


def online_payments_available(s: PaymentSettings) -> bool:
    return (s.razorpay_enabled and bool(s.razorpay_key_secret_enc)) or simulator_enabled()


def gateway_for(s: PaymentSettings) -> Gateway:
    if s.razorpay_enabled and s.razorpay_key_id and s.razorpay_key_secret_enc:
        return RazorpayGateway(s.razorpay_key_id, decrypt(s.razorpay_key_secret_enc))
    if simulator_enabled():
        return SimulatedGateway()
    raise PaymentError("online_unavailable", "Online payment is not available for this store.", 409)


def simulator_secret() -> str:
    """Per-store signing secret for the development simulator (never used in production)."""
    return hmac.new(
        settings.SECRET_KEY.encode(), f"sim:{require_tenant_id()}".encode(), hashlib.sha256
    ).hexdigest()


def checkout_secret(payment: Payment, s: PaymentSettings) -> str:
    """Secret that signed this payment's checkout callback."""
    if payment.simulated:
        if not simulator_enabled():
            raise PaymentError("simulator_disabled", "Simulated payments are not accepted.", 400)
        return simulator_secret()
    return decrypt(s.razorpay_key_secret_enc)


def public_key_id(s: PaymentSettings, payment: Payment) -> str:
    return "rzp_simulator" if payment.simulated else s.razorpay_key_id
