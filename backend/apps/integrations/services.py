"""Integration accounts: create, update, check keys, enable, disable, delete.

Keys are encrypted with the payments key ring (``PAYMENT_ENCRYPTION_KEY``), so no new secret has
to be backed up. Only "set / not set" and the last four characters of a secret ever leave the
server.

Status rules:

* a new account, or one whose keys or mode change, is ``draft`` and must pass "Test connection";
* enabling (``active``) needs a passing check since the last key change;
* a driver that finds the keys rejected at run time marks the account ``error``; a passing test
  puts it back to ``active``;
* ``disabled`` accounts are kept (shipments and logs may refer to them) but never used.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from cryptography.fernet import InvalidToken
from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.integrations import http, registry
from apps.integrations.models import IntegrationAccount
from apps.integrations.registry import FieldDef, ProviderDef
from core import crypto
from core.tenant_context import require_tenant_id

Status = IntegrationAccount.Status


class IntegrationError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


# ---------------------------------------------------------------------------
# Secrets
# ---------------------------------------------------------------------------
def _encrypt(values: dict[str, str]) -> str:
    if not values:
        return ""
    return crypto.fernet("payment").encrypt(json.dumps(values).encode()).decode()


def _decrypt(token: str) -> dict[str, str]:
    if not token:
        return {}
    try:
        data = json.loads(crypto.fernet("payment").decrypt(token.encode()).decode())
    except (InvalidToken, ValueError) as exc:
        raise IntegrationError(
            "secret_unreadable", "The saved keys cannot be read. Enter them again.", 409
        ) from exc
    return data if isinstance(data, dict) else {}


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------
def _module_on(defn: ProviderDef) -> bool:
    if defn.module is None:
        return True
    from apps.modules.services import is_module_enabled

    return is_module_enabled(defn.module)


def available_providers(*, for_seller: bool = False) -> list[ProviderDef]:
    """Providers this store may connect now (their module is on; sellers: only seller ones)."""
    return [p for p in registry.all_providers() if _module_on(p) and (p.sellers or not for_seller)]


def provider(code: str) -> ProviderDef:
    defn = registry.get(code)
    if defn is None:
        raise IntegrationError(
            "unknown_provider",
            "This service is not available.",
            400,
            {"provider": "Choose a supported service."},
        )
    return defn


# ---------------------------------------------------------------------------
# Field validation
# ---------------------------------------------------------------------------
def _clean(defn: FieldDef, raw: Any, prefix: str, errors: dict[str, str]) -> Any:
    key = f"{prefix}.{defn.name}"
    if defn.kind == "boolean":
        if not isinstance(raw, bool):
            errors[key] = "Choose yes or no."
        return raw
    if defn.kind == "number":
        try:
            value = float(raw)
        except (TypeError, ValueError):
            errors[key] = "Enter a number."
            return None
        return int(value) if value.is_integer() else value
    if not isinstance(raw, str):
        errors[key] = "Enter text."
        return None
    value = raw if defn.secret else raw.strip()
    if len(value) > defn.max_length:
        errors[key] = f"Use at most {defn.max_length} characters."
    if defn.kind == "choice" and value and value not in {c for c, _ in defn.choices}:
        errors[key] = "Choose one of the listed options."
    return value


def _merge(
    fields: tuple[FieldDef, ...],
    current: dict[str, Any],
    incoming: Any,
    prefix: str,
    errors: dict[str, str],
) -> dict[str, Any]:
    """Apply ``incoming`` over ``current``. An empty secret keeps the saved one."""
    if incoming is None:
        incoming = {}
    if not isinstance(incoming, dict):
        errors[prefix] = "Expected an object."
        return dict(current)
    known = {f.name: f for f in fields}
    for name in incoming:
        if name not in known:
            errors[f"{prefix}.{name}"] = "Unknown field."
    result = {k: v for k, v in current.items() if k in known or k.startswith("_")}
    for f in fields:
        if f.name not in incoming:
            continue
        raw = incoming[f.name]
        if f.secret and (raw is None or raw == ""):
            continue  # keep the saved secret
        if raw is None or raw == "":
            result.pop(f.name, None)
            continue
        value = _clean(f, raw, prefix, errors)
        if value is not None:
            result[f.name] = value
    for f in fields:
        if f.required and result.get(f.name) in (None, ""):
            errors.setdefault(f"{prefix}.{f.name}", "This field is required.")
    return result


# ---------------------------------------------------------------------------
# Public view of an account
# ---------------------------------------------------------------------------
def _hint(value: Any) -> str:
    text = str(value or "")
    return f"…{text[-4:]}" if len(text) >= 8 else ""


def public(account: IntegrationAccount) -> dict[str, Any]:
    defn = registry.get(account.provider)
    try:
        creds = _decrypt(account.credentials_enc)
        unreadable = False
    except IntegrationError:
        creds, unreadable = {}, True
    fields = defn.credentials if defn else ()
    return {
        "id": account.id,
        "provider": account.provider,
        "provider_name": defn.name if defn else account.provider,
        "kind": defn.kind if defn else "",
        "seller": account.seller_id,
        "seller_name": account.seller.display_name if account.seller_id else "",
        "mode": account.mode,
        "label": account.label,
        "status": account.status,
        "credentials": [
            {
                "name": f.name,
                "label": f.label,
                "secret": f.secret,
                "set": creds.get(f.name) not in (None, ""),
                "value": "" if f.secret else str(creds.get(f.name, "")),
                "hint": _hint(creds.get(f.name)) if f.secret else "",
            }
            for f in fields
        ],
        "credentials_unreadable": unreadable,
        "settings": dict(account.settings or {}),
        "last_checked_at": account.last_checked_at,
        "last_check_ok": account.last_check_ok,
        "last_check_message": account.last_check_message,
        "callback_token": account.callback_token,
        "created_at": account.created_at,
        "updated_at": account.updated_at,
    }


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------
def accounts(*, seller: Any = None, store_only: bool = False) -> Any:
    qs = IntegrationAccount.objects.select_related("seller").order_by("created_at")
    if seller is not None:
        return qs.filter(seller=seller)
    if store_only:
        return qs.filter(seller__isnull=True)
    return qs


def get_account(account_id: Any, *, seller: Any = None) -> IntegrationAccount:
    account = accounts(seller=seller).filter(pk=account_id).first()
    if account is None:
        raise IntegrationError("not_found", "Integration not found.", 404)
    return account


def usable_accounts(kind: str, *, seller: Any = None) -> list[IntegrationAccount]:
    """Active accounts of ``kind`` whose provider is still offered (used by the features)."""
    codes = {p.code for p in available_providers() if p.kind == kind}
    qs = IntegrationAccount.objects.filter(status=Status.ACTIVE, provider__in=codes)
    qs = qs.filter(seller=seller) if seller is not None else qs.filter(seller__isnull=True)
    return list(qs.order_by("created_at"))


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------
def _check_offered(defn: ProviderDef, seller: Any) -> None:
    if not _module_on(defn):
        raise IntegrationError(
            "module_disabled",
            f"Turn on the module for {defn.name} first.",
            400,
            {"provider": "This service's module is off."},
        )
    if seller is not None and not defn.sellers:
        raise IntegrationError(
            "not_for_sellers",
            f"Sellers cannot connect {defn.name}.",
            400,
            {"provider": "Not available to sellers."},
        )


def _mode(defn: ProviderDef, value: Any, errors: dict[str, str]) -> str:
    mode = value or defn.modes[-1]
    if mode not in defn.modes:
        errors["mode"] = "This service has no such mode."
    return str(mode)


def _label(value: Any, default: str, errors: dict[str, str]) -> str:
    if value is None:
        return default
    label = str(value).strip()
    if not label:
        errors["label"] = "Enter a name."
    elif len(label) > 80:
        errors["label"] = "Use at most 80 characters."
    return label


def _raise_if(errors: dict[str, str]) -> None:
    if errors:
        raise IntegrationError("invalid", "Please fix the highlighted fields.", 400, errors)


@transaction.atomic
def create_account(actor: User, data: dict[str, Any], *, seller: Any = None) -> IntegrationAccount:
    defn = provider(str(data.get("provider") or ""))
    _check_offered(defn, seller)
    errors: dict[str, str] = {}
    mode = _mode(defn, data.get("mode"), errors)
    label = _label(data.get("label"), defn.name, errors)
    creds = _merge(defn.credentials, {}, data.get("credentials"), "credentials", errors)
    opts = _merge(defn.settings, {}, data.get("settings"), "settings", errors)
    _raise_if(errors)
    account = IntegrationAccount.objects.create(
        tenant_id=require_tenant_id(),
        seller=seller,
        provider=defn.code,
        mode=mode,
        label=label,
        credentials_enc=_encrypt(creds),
        settings=opts,
        created_by_id=actor.pk,
    )
    audit.record(
        "integrations.account_created",
        actor=actor,
        target=account,
        changes={"provider": defn.code, "mode": mode, "seller": str(seller.pk) if seller else ""},
    )
    return account


@transaction.atomic
def update_account(
    actor: User, account: IntegrationAccount, data: dict[str, Any]
) -> IntegrationAccount:
    account = IntegrationAccount.objects.select_for_update().get(pk=account.pk)
    defn = provider(account.provider)
    errors: dict[str, str] = {}
    changed: list[str] = []
    keys_changed = False
    if "label" in data:
        account.label = _label(data["label"], account.label, errors)
        changed.append("label")
    if "mode" in data and data["mode"] != account.mode:
        account.mode = _mode(defn, data["mode"], errors)
        keys_changed = True
        changed.append("mode")
    if "credentials" in data:
        current = _decrypt(account.credentials_enc)
        merged = _merge(defn.credentials, current, data["credentials"], "credentials", errors)
        if merged != current:
            # Cached tokens belong to the old keys.
            merged = {k: v for k, v in merged.items() if not k.startswith("_")}
            account.credentials_enc = _encrypt(merged)
            keys_changed = True
            changed.append("credentials")
    if "settings" in data:
        account.settings = _merge(
            defn.settings, account.settings or {}, data["settings"], "settings", errors
        )
        changed.append("settings")
    _raise_if(errors)
    if keys_changed:
        account.status = Status.DRAFT
        account.last_check_ok = None
        account.last_checked_at = None
        account.last_check_message = ""
    if "enabled" in data:
        _set_enabled(account, bool(data["enabled"]))
        changed.append("enabled")
    account.save()
    audit.record(
        "integrations.account_updated", actor=actor, target=account, changes={"fields": changed}
    )
    return account


def _set_enabled(account: IntegrationAccount, enabled: bool) -> None:
    if not enabled:
        account.status = Status.DISABLED
        return
    defn = provider(account.provider)
    _check_offered(defn, account.seller)
    if not account.last_check_ok:
        raise IntegrationError(
            "check_required",
            "Test the connection successfully before enabling this integration.",
            409,
        )
    account.status = Status.ACTIVE


@dataclass(slots=True)
class Connection:
    """What a driver gets: the account, its decrypted keys, settings and mode."""

    account: IntegrationAccount
    credentials: dict[str, Any]
    settings: dict[str, Any]
    mode: str

    def request(self, method: str, url: str, **kwargs: Any) -> http.HttpResponse:
        return http.call(self.account, method, url, **kwargs)

    def cache(self, key: str) -> Any:
        """A value the driver cached with the keys (e.g. a login token)."""
        return self.credentials.get(f"_{key}")

    def set_cache(self, key: str, value: Any) -> None:
        """Store a value (encrypted, with the keys), e.g. a provider login token and its expiry."""
        with transaction.atomic():
            account = IntegrationAccount.objects.select_for_update().get(pk=self.account.pk)
            creds = _decrypt(account.credentials_enc)
            if value is None:
                creds.pop(f"_{key}", None)
            else:
                creds[f"_{key}"] = value
            account.credentials_enc = _encrypt(creds)
            account.save(update_fields=["credentials_enc", "updated_at"])
        self.credentials = creds
        self.account.credentials_enc = account.credentials_enc


def connection(account: IntegrationAccount) -> Connection:
    return Connection(
        account=account,
        credentials=_decrypt(account.credentials_enc),
        settings=dict(account.settings or {}),
        mode=account.mode,
    )


def test_account(actor: User, account: IntegrationAccount) -> IntegrationAccount:
    """Run the provider's check. The result is stored whether it passes or not."""
    defn = provider(account.provider)
    _check_offered(defn, account.seller)
    ok, message = True, ""
    try:
        message = defn.check(connection(account))
    except IntegrationError as exc:
        ok, message = False, exc.detail
    except http.ProviderUnreachable as exc:
        ok, message = False, str(exc)
    with transaction.atomic():
        account = IntegrationAccount.objects.select_for_update().get(pk=account.pk)
        account.last_checked_at = timezone.now()
        account.last_check_ok = ok
        account.last_check_message = (message or ("Connected." if ok else "Failed."))[:300]
        if ok and account.status == Status.ERROR:
            account.status = Status.ACTIVE
        elif not ok and account.status == Status.ACTIVE:
            account.status = Status.ERROR
        account.save()
    audit.record("integrations.account_tested", actor=actor, target=account, changes={"ok": ok})
    return account


def mark_error(account: IntegrationAccount, message: str) -> None:
    """A driver found the keys rejected while working; staff see it and must test again."""
    IntegrationAccount.objects.filter(pk=account.pk, status=Status.ACTIVE).update(
        status=Status.ERROR,
        last_check_ok=False,
        last_check_message=message[:300],
        last_checked_at=timezone.now(),
    )


def delete_account(actor: User, account: IntegrationAccount) -> None:
    try:
        with transaction.atomic():
            audit.record(
                "integrations.account_deleted",
                actor=actor,
                target=account,
                changes={"provider": account.provider},
            )
            account.delete()
    except ProtectedError as exc:
        raise IntegrationError(
            "in_use",
            "This integration has been used (e.g. for shipments). Disable it instead.",
            409,
        ) from exc
