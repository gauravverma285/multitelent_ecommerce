"""Razorpay settlement reconciliation and the go-live checklist (Phase 13).

Built to Razorpay's published Settlements API (razorpay.com/docs/api/settlements, read
2026-12-18); not yet verified with live keys.

``GET /v1/settlements/recon/combined?year=YYYY&month=MM&day=DD&count=…&skip=…`` (Basic auth with
the store's key id and secret) lists, for one day, every payment, refund, transfer and
adjustment with its settlement id and UTR, the fee and tax, and the net credit or debit. Amounts
are in paise, times in Unix seconds. Items are stored as ``SettlementItem`` (one per Razorpay
id, updated when fetched again) and matched to our payments and refunds by Razorpay's id.

The report: per settlement (gross, refunds, fees, tax, net, UTR), paid online payments not
settled after N days, settled items with no matching payment or refund, and fees per month.
"""

from __future__ import annotations

import base64
import csv
import io
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import Count, Exists, Min, OuterRef, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.integrations import http
from apps.payments import services as payments
from apps.payments.models import Payment, PaymentSettings, Refund, SettlementItem

RECON_URL = "https://api.razorpay.com/v1/settlements/recon/combined"
PAGE = 1000  # the documented maximum count
MAX_DAYS = 31
TYPES = {c for c, _ in SettlementItem.Type.choices}
PAID = (
    Payment.Status.PAID,
    Payment.Status.PARTIALLY_REFUNDED,
    Payment.Status.REFUNDED,
)


class ReconError(Exception):
    def __init__(self, code: str, detail: str, status: int = 400) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status = code, detail, status


# ---------------------------------------------------------------------------
# Go-live checklist
# ---------------------------------------------------------------------------
def key_mode(key_id: str) -> str:
    if key_id.startswith("rzp_live_"):
        return "live"
    if key_id.startswith("rzp_test_"):
        return "test"
    return ""


def checklist(s: PaymentSettings) -> list[dict[str, Any]]:
    """Each step to accept live payments, with whether it is done."""
    mode = key_mode(s.razorpay_key_id)
    return [
        {
            "code": "live_keys",
            "label": "Live API keys saved (key id starts with rzp_live_)",
            "done": mode == "live" and bool(s.razorpay_key_secret_enc),
            "detail": {"live": "Live keys.", "test": "Test keys: no real money moves."}.get(
                mode, "No key id yet."
            ),
        },
        {
            "code": "enabled",
            "label": "Razorpay turned on for checkout",
            "done": s.razorpay_enabled,
            "detail": "",
        },
        {
            "code": "webhook_secret",
            "label": "Webhook secret saved",
            "done": bool(s.razorpay_webhook_secret_enc),
            "detail": "",
        },
        {
            "code": "webhook_received",
            "label": "A signed webhook received from Razorpay",
            "done": s.last_webhook_at is not None,
            "detail": s.last_webhook_event,
        },
        {
            "code": "live_payment",
            "label": "A live payment received",
            "done": s.live_payment_at is not None,
            "detail": "",
        },
    ]


def note_webhook(event: str) -> None:
    """Called for every webhook whose signature checked out."""
    PaymentSettings.objects.filter(pk=payments.settings_for_tenant().pk).update(
        last_webhook_at=timezone.now(), last_webhook_event=event[:60]
    )


def note_paid(payment: Payment) -> None:
    """The first real payment made with live keys ticks the last checklist step."""
    if payment.simulated or payment.method != Payment.Method.RAZORPAY:
        return
    s = payments.settings_for_tenant()
    if s.live_payment_at is None and key_mode(s.razorpay_key_id) == "live":
        PaymentSettings.objects.filter(pk=s.pk, live_payment_at__isnull=True).update(
            live_payment_at=timezone.now()
        )


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------
def _auth(s: PaymentSettings) -> str:
    if not (s.razorpay_key_id and s.razorpay_key_secret_enc):
        raise ReconError("no_keys", "Enter the Razorpay key id and key secret first.", 409)
    secret = payments.decrypt(s.razorpay_key_secret_enc)
    return base64.b64encode(f"{s.razorpay_key_id}:{secret}".encode()).decode()


def _paise(value: Any) -> Decimal:
    try:
        return (Decimal(int(value or 0)) / 100).quantize(Decimal("0.01"))
    except (TypeError, ValueError):
        return Decimal("0.00")


def _when(value: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value), tz=UTC) if value else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _get(auth: str, day: date, skip: int) -> list[dict[str, Any]]:
    url = (
        f"{RECON_URL}?year={day.year}&month={day.month:02d}&day={day.day:02d}"
        f"&count={PAGE}&skip={skip}"
    )
    try:
        res = http.send(
            "GET",
            url,
            headers={"Authorization": f"Basic {auth}", "Accept": "application/json"},
            body=None,
            timeout=30,
        )
    except http.ProviderUnreachable as exc:
        raise ReconError("unreachable", str(exc), 502) from exc
    data = res.json()
    if not res.ok:
        err = data.get("error") if isinstance(data, dict) else None
        detail = str((err or {}).get("description") or "") if isinstance(err, dict) else ""
        if res.status == 401:
            raise ReconError("auth", "Razorpay refused the API keys.", 502)
        raise ReconError(
            "provider",
            f"Razorpay could not list settlements ({res.status})"
            + (f": {detail}" if detail else "."),
            502,
        )
    items = data.get("items") if isinstance(data, dict) else None
    return [i for i in (items or []) if isinstance(i, dict)]


def _store(item: dict[str, Any]) -> bool:
    entity_id = str(item.get("entity_id") or "")[:64]
    kind = str(item.get("type") or "")
    if not re.fullmatch(r"[a-z]{2,6}_[A-Za-z0-9]{1,40}", entity_id) or kind not in TYPES:
        return False
    values = {
        "type": kind,
        "amount": _paise(item.get("amount")),
        "credit": _paise(item.get("credit")),
        "debit": _paise(item.get("debit")),
        "fee": _paise(item.get("fee")),
        "tax": _paise(item.get("tax")),
        "currency": str(item.get("currency") or "INR")[:3],
        "settled": bool(item.get("settled")),
        "settlement_id": str(item.get("settlement_id") or "")[:64],
        "settlement_utr": str(item.get("settlement_utr") or "")[:64],
        "settled_at": _when(item.get("settled_at")),
        "occurred_at": _when(item.get("created_at")),
        "provider_order_id": str(item.get("order_id") or "")[:64],
        "provider_payment_id": str(item.get("payment_id") or "")[:64],
        "method": str(item.get("method") or "")[:20],
        "description": str(item.get("description") or "")[:255],
    }
    if kind == SettlementItem.Type.PAYMENT:
        values["payment"] = Payment.objects.filter(
            provider_payment_id=entity_id, method=Payment.Method.RAZORPAY
        ).first()
    elif kind == SettlementItem.Type.REFUND:
        values["refund"] = Refund.objects.filter(provider_refund_id=entity_id).first()
    SettlementItem.objects.update_or_create(entity_id=entity_id, defaults=values)
    return True


def fetch_day(day: date) -> int:
    s = payments.settings_for_tenant()
    auth = _auth(s)
    stored, skip = 0, 0
    while True:
        items = _get(auth, day, skip)
        with transaction.atomic():
            stored += sum(1 for i in items if _store(i))
        if len(items) < PAGE or skip > 50 * PAGE:
            return stored
        skip += PAGE


def fetch_range(start: date, end: date) -> dict[str, Any]:
    """Fetch every day from ``start`` to ``end`` (at most 31 days). The outcome is saved on the
    settings so staff see when the last fetch ran and why it failed."""
    if end < start:
        raise ReconError("invalid", "The end date is before the start date.")
    if (end - start).days >= MAX_DAYS:
        raise ReconError("invalid", f"Fetch at most {MAX_DAYS} days at a time.")
    if end > timezone.localdate():
        raise ReconError("invalid", "The end date is in the future.")
    s = payments.settings_for_tenant()
    stored, error = 0, ""
    try:
        day = start
        while day <= end:
            stored += fetch_day(day)
            day += timedelta(days=1)
    except ReconError as exc:
        error = exc.detail
        raise
    finally:
        PaymentSettings.objects.filter(pk=s.pk).update(
            recon_last_run_at=timezone.now(), recon_last_error=error[:300]
        )
    return {"items": stored, "days": (end - start).days + 1}


def fetch_now(actor: User, start: date, end: date) -> dict[str, Any]:
    result = fetch_range(start, end)
    audit.record(
        "payments.settlements_fetched",
        actor=actor,
        changes={"from": start.isoformat(), "to": end.isoformat(), **result},
    )
    return result


def fetch_recent() -> int:
    """Daily (Celery beat): the last three days, so items Razorpay settles late are caught."""
    today = timezone.localdate()
    return int(fetch_range(today - timedelta(days=3), today - timedelta(days=1))["items"])


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def settlements(start: date | None = None, end: date | None = None) -> list[dict[str, Any]]:
    qs = SettlementItem.objects.filter(settled=True).exclude(settlement_id="")
    if start:
        qs = qs.filter(settled_at__date__gte=start)
    if end:
        qs = qs.filter(settled_at__date__lte=end)
    rows = (
        qs.values("settlement_id")
        .annotate(
            utr=Min("settlement_utr"),
            settled_at=Min("settled_at"),
            items=Count("id"),
            gross=Sum("amount", filter=Q(type=SettlementItem.Type.PAYMENT)),
            refunds=Sum("debit", filter=Q(type=SettlementItem.Type.REFUND)),
            fees=Sum("fee"),
            tax=Sum("tax"),
            credit=Sum("credit"),
            debit=Sum("debit"),
        )
        .order_by("-settled_at")
    )
    zero = Decimal("0.00")
    return [
        {
            "settlement_id": r["settlement_id"],
            "utr": r["utr"] or "",
            "settled_at": r["settled_at"],
            "items": r["items"],
            "gross": r["gross"] or zero,
            "refunds": r["refunds"] or zero,
            "fees": r["fees"] or zero,
            "tax": r["tax"] or zero,
            "net": (r["credit"] or zero) - (r["debit"] or zero),
        }
        for r in rows[:500]
    ]


def unsettled(days: int | None = None) -> list[dict[str, Any]]:
    """Paid online payments with no settled recon item after ``days`` days (simulated payments
    never settle and are left out)."""
    s = payments.settings_for_tenant()
    days = s.recon_unsettled_days if days is None else days
    cutoff = timezone.now() - timedelta(days=days)
    settled = SettlementItem.objects.filter(
        type=SettlementItem.Type.PAYMENT, settled=True, entity_id=OuterRef("provider_payment_id")
    )
    qs = (
        Payment.objects.filter(
            method=Payment.Method.RAZORPAY,
            simulated=False,
            status__in=PAID,
            paid_at__lt=cutoff,
        )
        .exclude(provider_payment_id="")
        .annotate(is_settled=Exists(settled))
        .filter(is_settled=False)
        .select_related("order")
        .order_by("paid_at")
    )
    return [
        {
            "payment_id": p.provider_payment_id,
            "order_number": p.order.number,
            "amount": p.amount,
            "paid_at": p.paid_at,
            "days": (timezone.now() - p.paid_at).days if p.paid_at else 0,
        }
        for p in qs[:500]
    ]


def unmatched() -> list[dict[str, Any]]:
    """Settled payments and refunds we have no record of (another site on the same Razorpay
    account, a payment made outside the store, or data to look into)."""
    qs = SettlementItem.objects.filter(
        Q(type=SettlementItem.Type.PAYMENT, payment__isnull=True)
        | Q(type=SettlementItem.Type.REFUND, refund__isnull=True)
    ).order_by("-settled_at", "-occurred_at")
    return [
        {
            "entity_id": i.entity_id,
            "type": i.type,
            "amount": i.amount,
            "settlement_id": i.settlement_id,
            "settled_at": i.settled_at,
            "order_id": i.provider_order_id,
        }
        for i in qs[:500]
    ]


def monthly_fees() -> list[dict[str, Any]]:
    rows = (
        SettlementItem.objects.filter(settled=True, settled_at__isnull=False)
        .annotate(month=TruncMonth("settled_at"))
        .values("month")
        .annotate(
            items=Count("id"),
            fees=Sum("fee"),
            tax=Sum("tax"),
            gross=Sum("amount", filter=Q(type=SettlementItem.Type.PAYMENT)),
        )
        .order_by("-month")
    )
    zero = Decimal("0.00")
    return [
        {
            "month": r["month"].strftime("%Y-%m"),
            "items": r["items"],
            "gross": r["gross"] or zero,
            "fees": r["fees"] or zero,
            "tax": r["tax"] or zero,
        }
        for r in rows[:36]
    ]


def report(start: date | None = None, end: date | None = None) -> dict[str, Any]:
    s = payments.settings_for_tenant()
    return {
        "settlements": settlements(start, end),
        "unsettled": unsettled(),
        "unmatched": unmatched(),
        "monthly_fees": monthly_fees(),
        "unsettled_days": s.recon_unsettled_days,
        "last_run_at": s.recon_last_run_at,
        "last_error": s.recon_last_error,
    }


CSV_COLUMNS = {
    "settlements": [
        "settlement_id",
        "utr",
        "settled_at",
        "items",
        "gross",
        "refunds",
        "fees",
        "tax",
        "net",
    ],
    "unsettled": ["payment_id", "order_number", "amount", "paid_at", "days"],
    "unmatched": ["entity_id", "type", "amount", "settlement_id", "settled_at", "order_id"],
    "monthly_fees": ["month", "items", "gross", "fees", "tax"],
}


def _cell(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    text = str(value)
    # Spreadsheet formula injection: never start a cell with = + - @.
    return f"'{text}" if text[:1] in ("=", "+", "-", "@") and not _is_number(text) else text


def _is_number(text: str) -> bool:
    try:
        Decimal(text)
    except Exception:
        return False
    return True


def to_csv(kind: str, start: date | None = None, end: date | None = None) -> str:
    if kind not in CSV_COLUMNS:
        raise ReconError("invalid", "Choose settlements, unsettled, unmatched or monthly_fees.")
    rows = {
        "settlements": lambda: settlements(start, end),
        "unsettled": unsettled,
        "unmatched": unmatched,
        "monthly_fees": monthly_fees,
    }[kind]()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS[kind])
    for r in rows:
        writer.writerow([_cell(r[c]) for c in CSV_COLUMNS[kind]])
    return out.getvalue()


def update_unsettled_days(actor: User, days: Any) -> None:
    try:
        value = int(days)
    except (TypeError, ValueError):
        value = 0
    if not 1 <= value <= 30:
        raise ReconError("invalid", "Use 1 to 30 days.")
    s = payments.settings_for_tenant()
    PaymentSettings.objects.filter(pk=s.pk).update(recon_unsettled_days=value)
    audit.record("payments.recon_settings_updated", actor=actor, target=s, changes={"days": value})
