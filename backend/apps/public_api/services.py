"""API keys: scopes, creation, revocation and authentication."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import string
from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import PrincipalType, User
from apps.audit import services as audit
from apps.public_api.models import ApiKey
from apps.rbac.selectors import has_permission
from core.tenant_context import require_tenant_id

#: scope -> (description, the store permission its creator must hold)
SCOPES: dict[str, tuple[str, str]] = {
    "catalog:read": ("Read products and variants", "catalog.product.view"),
    "catalog:write": ("Create and update products", "catalog.product.edit"),
    "orders:read": ("Read orders", "orders.order.view"),
    "orders:write": ("Update order status and add shipments", "orders.order.edit"),
    "inventory:read": ("Read stock levels", "inventory.stock.view"),
    "inventory:write": ("Adjust stock", "inventory.adjustment.create"),
    "customers:read": ("Read customers", "customers.customer.view"),
}
MAX_ACTIVE_KEYS = 20
LAST_USED_EVERY = timedelta(minutes=1)
PERMISSION = "public_api.key.manage_settings"
_ALPHABET = string.ascii_lowercase + string.digits


class ApiKeyError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def module_enabled() -> bool:
    from apps.modules.services import is_module_enabled

    return is_module_enabled("public_api")


def require_enabled() -> None:
    if not module_enabled():
        raise ApiKeyError("not_found", "Not found.", 404)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def key_status(key: ApiKey, now: Any = None) -> str:
    now = now or timezone.now()
    if key.revoked_at:
        return "revoked"
    if key.expires_at and key.expires_at <= now:
        return "expired"
    return "active"


@transaction.atomic
def create_key(actor: User, data: dict[str, Any]) -> tuple[ApiKey, str]:
    errors: dict[str, str] = {}
    name = str(data.get("name") or "").strip()
    if not name:
        errors["name"] = "Name the key after the system that will use it."
    elif len(name) > 80:
        errors["name"] = "Use at most 80 characters."
    scopes = data.get("scopes")
    if not isinstance(scopes, list) or not scopes:
        errors["scopes"] = "Choose at least one scope."
        scopes = []
    else:
        unknown = [s for s in scopes if s not in SCOPES]
        lacking = [s for s in scopes if s in SCOPES and not has_permission(actor, SCOPES[s][1])]
        if unknown:
            errors["scopes"] = f"Unknown scopes: {', '.join(map(str, unknown))}."
        elif lacking:
            errors["scopes"] = (
                f"You cannot grant scopes you do not have yourself: {', '.join(lacking)}."
            )
    expires_at = None
    days = data.get("expires_in_days")
    if days not in (None, ""):
        try:
            n = int(days)
        except (TypeError, ValueError):
            n = 0
        if not 1 <= n <= 730:
            errors["expires_in_days"] = "Choose between 1 and 730 days, or no expiry."
        else:
            expires_at = timezone.now() + timedelta(days=n)
    if errors:
        raise ApiKeyError("invalid", "Please fix the highlighted fields.", 400, errors)
    active = [
        k for k in ApiKey.objects.filter(revoked_at__isnull=True) if key_status(k) == "active"
    ]
    if len(active) >= MAX_ACTIVE_KEYS:
        raise ApiKeyError("limit", f"A store can have at most {MAX_ACTIVE_KEYS} active keys.", 409)
    prefix = "ck_" + "".join(secrets.choice(_ALPHABET) for _ in range(10))
    full = f"{prefix}_{secrets.token_urlsafe(32)}"
    key = ApiKey.objects.create(
        tenant_id=require_tenant_id(),
        name=name,
        prefix=prefix,
        secret_hash=_hash(full),
        scopes=[s for s in SCOPES if s in scopes],
        created_by=actor,
        expires_at=expires_at,
    )
    audit.record(
        "public_api.key_created",
        actor=actor,
        target=key,
        changes={"prefix": prefix, "scopes": key.scopes},
    )
    return key, full


@transaction.atomic
def revoke_key(actor: User, key: ApiKey) -> ApiKey:
    key = ApiKey.objects.select_for_update().get(pk=key.pk)
    if key.revoked_at is None:
        key.revoked_at = timezone.now()
        key.save(update_fields=["revoked_at", "updated_at"])
        audit.record("public_api.key_revoked", actor=actor, target=key, changes={})
    return key


def get_key(key_id: Any) -> ApiKey:
    key = ApiKey.objects.select_related("created_by").filter(pk=key_id).first()
    if key is None:
        raise ApiKeyError("not_found", "API key not found.", 404)
    return key


def authenticate(raw: str) -> ApiKey | None:
    """The key for ``raw`` in the current store, if valid. Keys of other stores are invisible
    here (row-level security), so they fail exactly like unknown keys."""
    parts = raw.split("_")
    if len(parts) < 3 or parts[0] != "ck" or len(parts[1]) != 10:
        return None
    key = ApiKey.objects.select_related("created_by").filter(prefix=f"ck_{parts[1]}").first()
    if key is None or not hmac.compare_digest(key.secret_hash, _hash(raw)):
        return None
    if key_status(key) != "active":
        return None
    creator = key.created_by
    if (
        creator.principal_type != PrincipalType.TENANT_STAFF
        or creator.status != User.Status.ACTIVE
        or creator.tenant_id != key.tenant_id
    ):
        return None
    now = timezone.now()
    if key.last_used_at is None or now - key.last_used_at >= LAST_USED_EVERY:
        ApiKey.objects.filter(pk=key.pk).update(last_used_at=now)
        key.last_used_at = now
    return key
