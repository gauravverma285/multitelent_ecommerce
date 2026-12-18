"""Automatic seller payouts through RazorpayX (Phase 13).

Flow: staff propose payouts from sellers' available balances (above the store's minimum), staff
with ``marketplace.payout.approve`` approve them, a Celery task sends each one to RazorpayX with
an idempotency key, and webhooks plus polling bring the final status.

Money: the amount leaves the seller's available balance when the payout is proposed (a ``payout``
ledger entry linked to it), so proposed, approved and processing payouts are committed. A payout
that is cancelled, fails or is reversed gets a matching ``+amount`` entry, which returns the money
to the available balance. Each payout is restored at most once (the status change and the entry
happen under the payout's row lock).

Never paying twice: the idempotency key is fixed when the payout is proposed, and the body
(fund account, amount, mode, reference) is fixed at the first attempt; RazorpayX answers a retry
with the same key and body with the first result. A payout whose send could not be confirmed
(network error) stays ``approved`` with a note, and "Retry" sends the same key again; it is not
cancellable, because RazorpayX may already have it.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.integrations import http
from apps.integrations import services as integrations
from apps.integrations.models import IntegrationAccount, IntegrationCall
from apps.marketplace import razorpayx as driver
from apps.marketplace.models import LedgerEntry, Payout, Seller
from apps.marketplace.services import (
    ACCOUNT,
    IFSC,
    MarketplaceError,
    _text,
    require_active,
    settings_for_tenant,
)
from apps.notifications import sellers as seller_notify
from core.tenant_context import current_tenant

PS = Payout.Status
AccountStatus = IntegrationAccount.Status
IN_FLIGHT = (PS.PROPOSED, PS.APPROVED, PS.PROCESSING)
FINAL = (PS.PROCESSED, PS.REVERSED, PS.FAILED, PS.CANCELLED)
MODES = ("IMPS", "NEFT")
RECEIVER_PATH = "/api/v1/store/razorpayx-webhook"
UPI = re.compile(r"^[a-zA-Z0-9.\-_]{2,64}@[a-zA-Z0-9.\-]{2,35}$")

#: RazorpayX payout status → ours. ``queued`` (low balance), ``pending`` (approval workflow in
#: RazorpayX) and ``scheduled`` all mean RazorpayX has it and has not paid yet.
PROVIDER_STATUS = {
    "queued": PS.PROCESSING,
    "pending": PS.PROCESSING,
    "scheduled": PS.PROCESSING,
    "processing": PS.PROCESSING,
    "processed": PS.PROCESSED,
    "reversed": PS.REVERSED,
    "failed": PS.FAILED,
    "rejected": PS.FAILED,
    "cancelled": PS.CANCELLED,
}


class RetryLater(Exception):
    """The send could not be confirmed; the task tries again with the same key."""


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
def _accounts() -> list[IntegrationAccount]:
    return list(
        IntegrationAccount.objects.filter(provider=driver.PROVIDER_CODE, seller__isnull=True)
    )


def active_account() -> IntegrationAccount | None:
    account = settings_for_tenant().payout_account
    if account is None or account.status != AccountStatus.ACTIVE:
        return None
    return account


def public_settings() -> dict[str, Any]:
    s = settings_for_tenant()
    account = s.payout_account
    return {
        "account": str(account.pk) if account else None,
        "account_ready": account is not None and account.status == AccountStatus.ACTIVE,
        "minimum": s.payout_minimum,
        "mode": s.payout_mode,
        "mode_choices": list(MODES),
        "accounts": [{"id": str(a.pk), "label": a.label, "status": a.status} for a in _accounts()],
        "webhook_path": RECEIVER_PATH,
    }


@transaction.atomic
def update_settings(actor: User, data: dict[str, Any]) -> dict[str, Any]:
    require_active()
    s = settings_for_tenant()
    s = type(s).objects.select_for_update().get(pk=s.pk)
    errors: dict[str, str] = {}
    if "account" in data:
        raw = data.get("account")
        if raw in (None, ""):
            s.payout_account = None
        else:
            account = next((a for a in _accounts() if str(a.pk) == str(raw)), None)
            if account is None:
                errors["account"] = "Choose a RazorpayX account connected in Integrations."
            else:
                s.payout_account = account
    if "minimum" in data:
        try:
            minimum = Decimal(str(data.get("minimum")))
        except Exception:
            minimum = Decimal("-1")
        if not minimum.is_finite() or minimum < 1 or minimum > Decimal("9999999"):
            errors["minimum"] = "Use an amount of at least 1."
        else:
            s.payout_minimum = minimum.quantize(Decimal("0.01"))
    if "mode" in data:
        if data.get("mode") not in MODES:
            errors["mode"] = "Choose IMPS or NEFT."
        else:
            s.payout_mode = str(data["mode"])
    if errors:
        raise MarketplaceError("invalid", "Please fix the highlighted fields.", 400, errors)
    s.save()
    audit.record(
        "marketplace.payout_settings_updated",
        actor=actor,
        target=s,
        changes={
            "account": str(s.payout_account_id or ""),
            "minimum": str(s.payout_minimum),
            "mode": s.payout_mode,
        },
    )
    return public_settings()


# ---------------------------------------------------------------------------
# Seller payout details
# ---------------------------------------------------------------------------
def mask_upi(upi_id: str) -> str:
    name, _, handle = upi_id.partition("@")
    return f"{name[:2]}•••@{handle}" if handle else ""


def destination(seller: Seller) -> str:
    if seller.payout_method == "upi":
        return f"UPI {mask_upi(seller.upi_id)}" if seller.upi_id else "UPI (not set)"
    return f"Bank •••• {seller.bank_account_last4} ({seller.bank_ifsc})"


def payout_details(seller: Seller) -> dict[str, Any]:
    return {
        "method": seller.payout_method,
        "bank_account_name": seller.bank_account_name,
        "bank_ifsc": seller.bank_ifsc,
        "bank_account": f"•••• {seller.bank_account_last4}",
        "upi_id": mask_upi(seller.upi_id),
        "destination": destination(seller),
        "changed_at": seller.payout_details_changed_at,
        "locked": Payout.objects.filter(
            seller=seller, status__in=(PS.APPROVED, PS.PROCESSING)
        ).exists(),
    }


@transaction.atomic
def update_payout_details(seller: Seller, data: dict[str, Any]) -> dict[str, Any]:
    """The seller's own bank account or UPI id. Refused while a payout is approved or being
    paid (it would go to the details staff approved); the seller is emailed about each change."""
    from apps.payments.services import encrypt

    seller = Seller.objects.select_for_update().get(pk=seller.pk)
    if Payout.objects.filter(seller=seller, status__in=(PS.APPROVED, PS.PROCESSING)).exists():
        raise MarketplaceError(
            "payout_in_progress",
            "A payout to your current details is in progress. Try again when it is paid.",
            409,
        )
    errors: dict[str, str] = {}
    method = data.get("method")
    if method not in ("bank", "upi"):
        raise MarketplaceError(
            "invalid", "Please fix the highlighted fields.", 400, {"method": "Bank or UPI."}
        )
    changes: dict[str, Any] = {"method": method}
    if method == "upi":
        upi_id = str(data.get("upi_id") or "").strip()
        if not upi_id and seller.upi_id:
            upi_id = seller.upi_id  # keep the saved one
        if not UPI.match(upi_id) or len(upi_id) > 100:
            errors["upi_id"] = "Enter a UPI id like name@bank."
        else:
            seller.upi_id = upi_id
            changes["upi_id"] = mask_upi(upi_id)
    else:
        name = _text(data, "bank_account_name", errors, max_length=120)
        ifsc = str(data.get("bank_ifsc") or "").strip().upper()
        if not IFSC.match(ifsc):
            errors["bank_ifsc"] = "Enter a valid IFSC (e.g. HDFC0001234)."
        number = re.sub(r"\s", "", str(data.get("bank_account_number") or ""))
        if number:
            if not ACCOUNT.match(number):
                errors["bank_account_number"] = "Enter the account number (9 to 18 digits)."
        elif ifsc != seller.bank_ifsc or name != seller.bank_account_name:
            errors["bank_account_number"] = "Enter the account number again to change the bank."
        if not errors:
            seller.bank_account_name, seller.bank_ifsc = name, ifsc
            if number:
                seller.bank_account_number_enc = encrypt(number)
                seller.bank_account_last4 = number[-4:]
            changes.update(bank_ifsc=ifsc, bank_account=f"•••• {seller.bank_account_last4}")
    if errors:
        raise MarketplaceError("invalid", "Please fix the highlighted fields.", 400, errors)
    seller.payout_method = method
    seller.payout_details_changed_at = timezone.now()
    seller.save()
    audit.record(
        "marketplace.seller_payout_details_changed",
        actor=seller.user,
        target=seller,
        changes=changes,
    )
    seller_notify.payout_details_changed(seller)
    return payout_details(seller)


def _fund_details(seller: Seller) -> dict[str, str]:
    from apps.payments.services import decrypt

    if seller.payout_method == "upi":
        if not seller.upi_id:
            raise MarketplaceError("no_details", "The seller has not added a UPI id.", 409)
        return {"method": "upi", "upi_id": seller.upi_id}
    number = decrypt(seller.bank_account_number_enc)
    if not number:
        raise MarketplaceError("no_details", "The seller's bank account cannot be read.", 409)
    name = driver.clean_name(
        seller.bank_account_name, max_length=120, fallback=seller.business_name or "Seller"
    )
    return {
        "method": "bank",
        "name": name,
        "ifsc": seller.bank_ifsc,
        "account_number": number,
    }


def _fund_account(conn: integrations.Connection, seller_id: Any) -> str:
    """The seller's RazorpayX fund account for their current details, created when missing.
    Called outside a transaction (it makes network calls); the ids are saved under a lock."""
    seller = Seller.objects.get(pk=seller_id)
    details = _fund_details(seller)
    # The first 8 characters tie the ids to the RazorpayX account they were created in; the
    # rest is a hash of the details the fund account was made for.
    prefix = str(conn.account.pk)[:8]
    key = (
        prefix
        + hashlib.sha256(
            json.dumps({"account": str(conn.account.pk), **details}, sort_keys=True).encode()
        ).hexdigest()[:56]
    )
    if seller.rzpx_fund_account_id and seller.rzpx_fund_key == key:
        return seller.rzpx_fund_account_id
    contact_id = seller.rzpx_contact_id
    if not contact_id or not seller.rzpx_fund_key.startswith(prefix):
        # A new account (or none yet) gets its own contact.
        contact_id = driver.create_contact(
            conn,
            name=driver.clean_name(
                seller.business_name, max_length=50, fallback=f"Seller {seller.slug}"
            ),
            email=seller.email,
            phone=seller.phone,
            ref=str(seller.pk),
        )
    fund_id = driver.create_fund_account(conn, contact_id, details)
    Seller.objects.filter(pk=seller.pk).update(
        rzpx_contact_id=contact_id,
        rzpx_fund_account_id=fund_id,
        rzpx_fund_key=key,
    )
    return fund_id


# ---------------------------------------------------------------------------
# Balances
# ---------------------------------------------------------------------------
def in_payout(seller: Seller) -> Decimal:
    return Payout.objects.filter(seller=seller, status__in=IN_FLIGHT).aggregate(s=Sum("amount"))[
        "s"
    ] or Decimal("0")


def _available(seller: Seller) -> Decimal:
    return LedgerEntry.objects.filter(seller=seller, available_at__lte=timezone.now()).aggregate(
        s=Sum("amount")
    )["s"] or Decimal("0")


# ---------------------------------------------------------------------------
# Propose, approve, cancel, retry
# ---------------------------------------------------------------------------
def _require_account() -> IntegrationAccount:
    account = active_account()
    if account is None:
        raise MarketplaceError(
            "no_payout_account",
            "Choose an enabled RazorpayX account in payout settings first.",
            409,
        )
    return account


def propose(actor: User) -> list[Payout]:
    """One proposal per approved seller whose available balance reaches the minimum and who has
    no payout in progress. The amount is the whole available balance."""
    require_active()
    account = _require_account()
    s = settings_for_tenant()
    out: list[Payout] = []
    for seller_id in Seller.objects.filter(status=Seller.Status.APPROVED).values_list(
        "pk", flat=True
    ):
        with transaction.atomic():
            seller = Seller.objects.select_for_update().get(pk=seller_id)
            if Payout.objects.filter(seller=seller, status__in=IN_FLIGHT).exists():
                continue
            if seller.payout_method == "upi" and not seller.upi_id:
                continue
            amount = _available(seller)
            if amount < s.payout_minimum or amount <= 0:
                continue
            payout = Payout.objects.create(
                seller=seller,
                amount=amount,
                method=Payout.Method.RAZORPAYX,
                status=PS.PROPOSED,
                mode="UPI" if seller.payout_method == "upi" else s.payout_mode,
                account=account,
                idempotency_key=str(uuid.uuid4()),
                created_by_id=actor.pk,
            )
            LedgerEntry.objects.create(
                seller=seller,
                kind=LedgerEntry.Kind.PAYOUT,
                amount=-amount,
                available_at=timezone.now(),
                payout=payout,
                note="Payout proposed",
                created_by_id=actor.pk,
            )
            out.append(payout)
    if out:
        audit.record(
            "marketplace.payouts_proposed",
            actor=actor,
            changes={"count": len(out), "total": str(sum(p.amount for p in out))},
        )
    return out


def approve(actor: User, ids: list[Any]) -> list[Payout]:
    require_active()
    _require_account()
    tenant = current_tenant()
    approved: list[Payout] = []
    with transaction.atomic():
        for payout in Payout.objects.select_for_update().filter(pk__in=ids, status=PS.PROPOSED):
            payout.status = PS.APPROVED
            payout.approved_by_id = actor.pk
            payout.approved_at = timezone.now()
            payout.save(update_fields=["status", "approved_by_id", "approved_at", "updated_at"])
            approved.append(payout)
        if approved:
            audit.record(
                "marketplace.payouts_approved",
                actor=actor,
                changes={"ids": [str(p.pk) for p in approved]},
            )
            _queue(tenant, [p.pk for p in approved])
    return approved


def _queue(tenant: Any, ids: list[Any]) -> None:
    from apps.marketplace.tasks import send_payout

    if tenant is None:
        return
    for pk in ids:
        transaction.on_commit(
            lambda pk=pk: send_payout.delay(tenant_id=str(tenant.pk), payout_id=str(pk))
        )


def cancel(actor: User, payout: Payout) -> Payout:
    with transaction.atomic():
        payout = Payout.objects.select_for_update().get(pk=payout.pk)
        if payout.status == PS.APPROVED and payout.attempts > 0:
            raise MarketplaceError(
                "already_sent",
                "This payout was already sent to RazorpayX. Use Retry to confirm what happened.",
                409,
            )
        if payout.status not in (PS.PROPOSED, PS.APPROVED):
            raise MarketplaceError("bad_status", "Only proposed or approved payouts.", 409)
        _restore(payout, PS.CANCELLED, f"Cancelled by {actor.email}.")
    audit.record("marketplace.payout_cancelled", actor=actor, target=payout)
    return payout


def retry(actor: User, payout: Payout) -> Payout:
    """Send an approved payout again with the same key (after a send that was not confirmed)."""
    with transaction.atomic():
        payout = Payout.objects.select_for_update().get(pk=payout.pk)
        if payout.status != PS.APPROVED or payout.provider_payout_id:
            raise MarketplaceError("bad_status", "Only approved payouts not yet accepted.", 409)
        payout.failure_reason = ""
        payout.save(update_fields=["failure_reason", "updated_at"])
        _queue(current_tenant(), [payout.pk])
    audit.record("marketplace.payout_retried", actor=actor, target=payout)
    return payout


def _restore(payout: Payout, status: str, reason: str) -> None:
    """Final failure: the amount returns to the seller's available balance (once). The caller
    holds the payout's row lock."""
    if payout.status in FINAL:
        return
    payout.status = status
    payout.failure_reason = reason[:300]
    payout.save(update_fields=["status", "failure_reason", "updated_at"])
    if payout.method == Payout.Method.RAZORPAYX:
        LedgerEntry.objects.create(
            seller_id=payout.seller_id,
            kind=LedgerEntry.Kind.PAYOUT,
            amount=payout.amount,
            available_at=timezone.now(),
            payout=payout,
            note=f"Payout {payout.get_status_display().lower()}: returned to balance",
        )


# ---------------------------------------------------------------------------
# Sending and status
# ---------------------------------------------------------------------------
def _store_name() -> str:
    tenant = current_tenant()
    return getattr(tenant, "name", "") or "Seller payout"


def send(payout_id: Any, *, final: bool) -> str:
    with transaction.atomic():
        payout = Payout.objects.select_for_update().filter(pk=payout_id).first()
        if payout is None or payout.status != PS.APPROVED or payout.provider_payout_id:
            return "skipped"
        account = payout.account
        if account is None or account.status != AccountStatus.ACTIVE:
            _restore(payout, PS.FAILED, "The RazorpayX account is not enabled.")
            return "failed"
        payout.attempts += 1
        payout.sent_at = payout.sent_at or timezone.now()
        payout.save(update_fields=["attempts", "sent_at", "updated_at"])
    conn = integrations.connection(account)
    try:
        if not payout.fund_account_id:
            fund_id = _fund_account(conn, payout.seller_id)
            Payout.objects.filter(pk=payout.pk, fund_account_id="").update(fund_account_id=fund_id)
            payout.refresh_from_db()
        body = driver.payout_body(
            conn,
            fund_account_id=payout.fund_account_id,
            amount_paise=int(payout.amount * 100),
            mode=payout.mode,
            reference_id=str(payout.pk),
            text=f"{_store_name()} payout",
        )
        entity = driver.create_payout(conn, body, payout.idempotency_key)
    except MarketplaceError as exc:
        return _send_failed(payout, exc.detail)
    except driver.PayoutProviderError as exc:
        if exc.auth:
            integrations.mark_error(account, exc.detail)
        if exc.retry:
            return _unconfirmed(payout, exc.detail, final)
        # A 4xx answer: RazorpayX refused the request, so nothing was created.
        return _send_failed(payout, exc.detail)
    except http.ProviderUnreachable as exc:
        return _unconfirmed(payout, str(exc), final)
    apply_entity(entity)
    return "sent"


def _unconfirmed(payout: Payout, detail: str, final: bool) -> str:
    note = (
        f"Not confirmed by RazorpayX ({detail[:200]}). Retry sends it again safely."
        if final
        else f"Will try again: {detail[:250]}"
    )
    Payout.objects.filter(pk=payout.pk, status=PS.APPROVED).update(failure_reason=note[:300])
    if final:
        return "unconfirmed"
    raise RetryLater(detail)


def _send_failed(payout: Payout, detail: str) -> str:
    with transaction.atomic():
        locked = Payout.objects.select_for_update().get(pk=payout.pk)
        if locked.status == PS.APPROVED and not locked.provider_payout_id:
            _restore(locked, PS.FAILED, detail)
    return "failed"


def apply_entity(entity: dict[str, Any]) -> bool:
    """Apply a RazorpayX payout entity (from a create, a fetch or a webhook). Statuses only move
    forward; a final status is never changed."""
    if not isinstance(entity, dict) or entity.get("entity", "payout") != "payout":
        return False
    pid = str(entity.get("id") or "")
    ref = str(entity.get("reference_id") or "")
    with transaction.atomic():
        # By RazorpayX's id; else by our reference (a webhook can arrive before the create
        # answer was saved), only if that payout has no other RazorpayX id.
        payout = None
        if pid:
            payout = Payout.objects.select_for_update().filter(provider_payout_id=pid).first()
        if payout is None and _is_uuid(ref):
            payout = (
                Payout.objects.select_for_update()
                .filter(pk=ref, method=Payout.Method.RAZORPAYX)
                .first()
            )
            if payout is not None and payout.provider_payout_id not in ("", pid):
                return False
        if payout is None:
            return False
        if int(entity.get("amount") or 0) != int(payout.amount * 100):
            return False  # not ours, or tampered
        if pid and not payout.provider_payout_id:
            payout.provider_payout_id = pid[:40]
        raw = str(entity.get("status") or "")
        payout.provider_status = raw[:20]
        target = PROVIDER_STATUS.get(raw)
        details = (
            entity.get("status_details") if isinstance(entity.get("status_details"), dict) else {}
        )
        reason = str((details or {}).get("description") or "")
        if payout.status in FINAL or target is None:
            payout.save(update_fields=["provider_payout_id", "provider_status", "updated_at"])
            return True
        if target == PS.PROCESSING:
            payout.status = PS.PROCESSING
            payout.failure_reason = reason[:300] if raw == "queued" else ""
            payout.save()
        elif target == PS.PROCESSED:
            payout.status = PS.PROCESSED
            payout.reference = str(entity.get("utr") or "")[:60] or pid[:60]
            payout.processed_at = timezone.now()
            payout.failure_reason = ""
            payout.save()
            seller_notify.payout(payout)
        else:
            payout.save(update_fields=["provider_payout_id", "provider_status", "updated_at"])
            _restore(payout, target, reason or f"RazorpayX marked the payout {raw}.")
            seller_notify.payout_returned(payout)
    return True


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def refresh(payout: Payout) -> Payout:
    """Ask RazorpayX for the payout's status (staff "Check status", and the poll)."""
    if not payout.provider_payout_id or payout.account is None:
        raise MarketplaceError("not_sent", "RazorpayX has not accepted this payout yet.", 409)
    try:
        entity = driver.fetch_payout(
            integrations.connection(payout.account), payout.provider_payout_id
        )
    except driver.PayoutProviderError as exc:
        raise MarketplaceError("provider", exc.detail, 502) from exc
    except http.ProviderUnreachable as exc:
        raise MarketplaceError("provider", str(exc), 502) from exc
    apply_entity(entity)
    payout.refresh_from_db()
    return payout


def poll_open() -> int:
    """Payouts RazorpayX has but has not finished (webhooks usually arrive first)."""
    done = 0
    stale = timezone.now() - timedelta(minutes=30)
    for payout in (
        Payout.objects.filter(
            status=PS.PROCESSING, updated_at__lt=stale, method=Payout.Method.RAZORPAYX
        )
        .exclude(provider_payout_id="")
        .select_related("account")[:200]
    ):
        try:
            refresh(payout)
            done += 1
        except MarketplaceError:
            continue
    return done


# ---------------------------------------------------------------------------
# Webhook
# ---------------------------------------------------------------------------
class WebhookError(Exception):
    def __init__(self, code: str, detail: str, status: int) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status = code, detail, status


def receive(body: bytes, signature: str) -> str:
    """A RazorpayX webhook on the store's domain, signed with the store's webhook secret."""
    started = timezone.now()
    account = settings_for_tenant().payout_account
    if account is None:
        raise WebhookError("not_found", "Payouts are not set up.", 404)
    secret = str(integrations.connection(account).credentials.get("webhook_secret") or "")
    if not driver.signature_valid(secret, body, signature):
        _log_in(account, started, 401, "Signature did not match the webhook secret.")
        raise WebhookError("unauthorized", "Bad signature.", 401)
    try:
        data = json.loads(body.decode())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        _log_in(account, started, 400, "Not JSON.")
        raise WebhookError("invalid", "Not JSON.", 400) from exc
    event = str(data.get("event") or "") if isinstance(data, dict) else ""
    result = "ignored"
    if event.startswith("payout.") and isinstance(data, dict):
        entity = ((data.get("payload") or {}).get("payout") or {}).get("entity")
        if isinstance(entity, dict) and apply_entity(entity):
            result = "applied"
    _log_in(account, started, 200, "")
    return result


def _log_in(account: IntegrationAccount, started: Any, status: int, error: str) -> None:
    IntegrationCall.objects.create(
        tenant_id=account.tenant_id,
        account=account,
        direction=IntegrationCall.Direction.IN,
        method="POST",
        path=RECEIVER_PATH,
        status_code=status,
        ok=status == 200,
        duration_ms=int((timezone.now() - started).total_seconds() * 1000),
        error=error[:300],
    )
