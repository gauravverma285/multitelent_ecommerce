"""Till shifts, cash in/out, refunds at the till and receipt data (Phase 12, module ``pos``).

Expected cash in the drawer = opening float + cash sales - cash refunds + cash in - cash out.
Cash refunds count against the shift they were paid out of, whichever shift made the sale.
"""

from __future__ import annotations

import hashlib
import hmac
from collections import defaultdict
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.inventory import services as inventory
from apps.orders import services as orders
from apps.orders.models import Order, ReturnLine, ReturnRequest
from apps.payments.models import Payment, Refund
from apps.pos.models import CashMovement, PosSettings, Shift
from apps.pos.services import PosError, _location, _money, require_enabled
from core.tenant_context import require_tenant_id

ZERO = Decimal("0.00")
PAID = (
    Payment.Status.PAID,
    Payment.Status.COLLECTED,
    Payment.Status.PARTIALLY_REFUNDED,
    Payment.Status.REFUNDED,
)


def settings_for_tenant() -> PosSettings:
    s = PosSettings.objects.first()
    if s is None:
        # First use: shifts are required for new POS set-ups, not for stores already selling.
        existing = Order.objects.filter(channel=Order.Channel.POS).exists()
        PosSettings.objects.bulk_create(
            [PosSettings(require_shift=not existing, tenant_id=require_tenant_id())],
            ignore_conflicts=True,
        )
        s = PosSettings.objects.get()
    return s


@transaction.atomic
def update_settings(actor: User, data: dict[str, Any]) -> PosSettings:
    s = settings_for_tenant()
    if "require_shift" in data:
        s.require_shift = bool(data["require_shift"])
    s.save()
    audit.record("pos.settings_updated", actor=actor, target=s)
    return s


def _shift(raw: Any, *, lock: bool = False) -> Shift:
    qs = Shift.objects.select_for_update() if lock else Shift.objects.all()
    shift = qs.filter(pk=raw).first() if raw and len(str(raw)) == 36 else None
    if shift is None:
        raise PosError("invalid", "Choose the shift.", 400, {"shift": "Not found."})
    return shift


def shift_for_sale(raw: Any, location_id: Any) -> Shift | None:
    """The open shift a sale or refund is recorded on (required when the store says so)."""
    required = settings_for_tenant().require_shift  # decided before this sale exists
    if raw in (None, ""):
        if required:
            raise PosError("shift_required", "Open a shift on this till before selling.", 409)
        return None
    shift = _shift(raw, lock=True)
    if shift.status != Shift.Status.OPEN:
        raise PosError("shift_closed", "This shift is closed. Open a new one.", 409)
    if location_id is not None and shift.location_id != location_id:
        raise PosError("invalid", "This shift is for another shop.", 400, {"shift": "Other shop."})
    return shift


@transaction.atomic
def open_shift(actor: User, data: dict[str, Any]) -> Shift:
    require_enabled()
    settings_for_tenant()
    loc = _location(data.get("location"))
    register = str(data.get("register") or "Till 1").strip()[:40] or "Till 1"
    opening = _money(data.get("opening_float"), "opening_float")
    if opening is None:
        raise PosError(
            "invalid", "Enter the float.", 400, {"opening_float": "Required (0 is fine)."}
        )
    try:
        with transaction.atomic():
            shift = Shift.objects.create(
                number=inventory.next_number("SH"),
                location=loc,
                register=register,
                opening_float=opening,
                opened_by_id=actor.pk,
                opened_at=timezone.now(),
            )
    except IntegrityError as exc:
        raise PosError(
            "shift_open",
            f"{register} at {loc.name} already has an open shift. Close it first.",
            409,
        ) from exc
    audit.record(
        "pos.shift_opened",
        actor=actor,
        target=shift,
        changes={"number": shift.number, "register": register, "float": str(opening)},
    )
    return shift


@transaction.atomic
def cash_movement(actor: User, shift: Shift, data: dict[str, Any]) -> CashMovement:
    shift = _shift(shift.pk, lock=True)
    if shift.status != Shift.Status.OPEN:
        raise PosError("shift_closed", "This shift is closed.", 409)
    kind = data.get("kind")
    if kind not in CashMovement.Kind.values:
        raise PosError("invalid", "Cash in or cash out?", 400, {"kind": "Required."})
    reason = data.get("reason")
    if reason not in CashMovement.Reason.values:
        raise PosError("invalid", "Choose a reason.", 400, {"reason": "Required."})
    amount = _money(data.get("amount"), "amount")
    if amount is None or amount <= 0:
        raise PosError("invalid", "Enter an amount.", 400, {"amount": "More than 0."})
    if kind == CashMovement.Kind.OUT and amount > report(shift)["expected_cash"]:
        raise PosError("invalid", "More than the drawer holds.", 400, {"amount": "Too much."})
    mv = CashMovement.objects.create(
        shift=shift,
        kind=kind,
        amount=amount,
        reason=reason,
        note=str(data.get("note") or "").strip()[:200],
        created_by_id=actor.pk,
    )
    audit.record(
        f"pos.cash_{kind}",
        actor=actor,
        target=shift,
        changes={"amount": str(amount), "reason": reason},
    )
    return mv


def report(shift: Shift) -> dict[str, Any]:
    """Totals for the shift: sales and refunds by tender, cash in/out, expected cash."""
    sales: dict[str, Decimal] = defaultdict(lambda: ZERO)
    count = 0
    for p in Payment.objects.filter(order__pos_shift=shift, status__in=PAID):
        sales[p.method] += p.amount
    count = Order.objects.filter(pos_shift=shift).count()
    refunds: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for r in Refund.objects.filter(pos_shift=shift).select_related("payment"):
        refunds[r.payment.method] += r.amount
    cash_in = sum(
        (m.amount for m in shift.cash_movements.all() if m.kind == CashMovement.Kind.IN), ZERO
    )
    cash_out = sum(
        (m.amount for m in shift.cash_movements.all() if m.kind == CashMovement.Kind.OUT), ZERO
    )
    cash = Payment.Method.CASH
    expected = shift.opening_float + sales[cash] - refunds[cash] + cash_in - cash_out
    tenders = sorted(set(sales) | set(refunds))
    return {
        "sale_count": count,
        "tenders": [
            {
                "method": t,
                "label": Payment.Method(t).label,
                "sales": sales[t],
                "refunds": refunds[t],
                "net": sales[t] - refunds[t],
            }
            for t in tenders
        ],
        "cash_sales": sales[cash],
        "cash_refunds": refunds[cash],
        "cash_in": cash_in,
        "cash_out": cash_out,
        "expected_cash": expected,
        "counted_cash": shift.counted_cash,
        "variance": (shift.counted_cash - expected) if shift.counted_cash is not None else None,
    }


@transaction.atomic
def close_shift(actor: User, shift: Shift, data: dict[str, Any]) -> Shift:
    shift = _shift(shift.pk, lock=True)
    if shift.status != Shift.Status.OPEN:
        raise PosError("shift_closed", "This shift is already closed.", 409)
    counted = _money(data.get("counted_cash"), "counted_cash")
    if counted is None:
        raise PosError(
            "invalid", "Count the cash in the drawer.", 400, {"counted_cash": "Required."}
        )
    expected = report(shift)["expected_cash"]
    shift.status, shift.closed_by_id, shift.closed_at = (
        Shift.Status.CLOSED,
        actor.pk,
        timezone.now(),
    )
    shift.expected_cash, shift.counted_cash = expected, counted
    shift.note = str(data.get("note") or "").strip()[:300]
    shift.save()
    audit.record(
        "pos.shift_closed",
        actor=actor,
        target=shift,
        changes={"expected": str(expected), "counted": str(counted)},
    )
    return shift


# ---------------------------------------------------------------------------
# Refund at the till
# ---------------------------------------------------------------------------
def find_sale(code: str) -> Order | None:
    """A POS sale by order number or invoice (receipt) number."""
    code = (code or "").strip().upper()[:40]
    if not code:
        return None
    qs = Order.objects.filter(channel=Order.Channel.POS).prefetch_related("lines")
    return qs.filter(number=code).first() or qs.filter(invoice_number=code).first()


def returnable(order: Order) -> dict[str, int]:
    return orders._returnable(order)


@transaction.atomic
def till_refund(actor: User, order: Order, data: dict[str, Any]) -> ReturnRequest:
    """Refund chosen lines of an in-store sale through the normal return and refund services.
    The money goes back by the original tender; cash comes out of the given shift's drawer."""
    require_enabled()
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.channel != Order.Channel.POS or order.status != Order.Status.DELIVERED:
        raise PosError("not_refundable", "Only completed in-store sales can be refunded here.", 409)
    shift = None
    if data.get("shift") not in (None, "") or order.payment_method == Payment.Method.CASH:
        shift = shift_for_sale(data.get("shift"), None)
    reason = data.get("reason") or "other"
    if reason not in orders.RETURN_REASONS:
        raise PosError("invalid", "Choose a reason.", 400, {"reason": "Required."})
    allowed = returnable(order)
    raw = data.get("lines") if isinstance(data.get("lines"), dict) else {}
    lines = {str(k): q for k, q in raw.items() if isinstance(q, int) and q > 0}
    errors = {
        f"lines.{k}": f"At most {allowed.get(k, 0)}."
        for k, q in lines.items()
        if q > allowed.get(k, 0)
    }
    if not lines:
        errors["lines"] = "Choose what to refund."
    if errors:
        raise PosError("invalid", "Please fix the refund.", 400, errors)
    if shift is not None and order.payment_method == Payment.Method.CASH:
        value = sum(
            (
                (ln.net_total * lines[str(ln.pk)] / ln.quantity).quantize(Decimal("0.01"))
                for ln in order.lines.all()
                if str(ln.pk) in lines
            ),
            ZERO,
        )
        if value > report(shift)["expected_cash"]:
            raise PosError("no_cash", "Not enough cash in the drawer for this refund.", 409)
    rr = ReturnRequest.objects.create(
        order=order,
        number=f"{order.number}-R{order.returns.count() + 1}",
        reason=reason,
        customer_note="Refund at the till.",
    )
    for k, q in lines.items():
        ReturnLine.objects.create(return_request=rr, order_line_id=k, quantity=q)
    before = set(Refund.objects.filter(payment__order=order).values_list("pk", flat=True))
    try:
        orders.decide_return(actor, rr, True, "Refunded at the till.")
        orders.receive_return(actor, rr, data.get("restock", True) is not False)
        rr = orders.refund_return(actor, rr)
    except orders.OrderError as exc:
        raise PosError(exc.code, exc.detail, exc.status) from exc
    if shift is not None:
        Refund.objects.filter(payment__order=order).exclude(pk__in=before).update(pos_shift=shift)
    audit.record(
        "pos.till_refund",
        actor=actor,
        target=order,
        changes={"return": rr.number, "amount": str(rr.refund_amount)},
    )
    return rr


# ---------------------------------------------------------------------------
# Receipt
# ---------------------------------------------------------------------------
def receipt_key(order: Order) -> str:
    """A stable secret for the receipt's QR link: the same on every reprint."""
    msg = f"pos-receipt:{order.tenant_id}:{order.pk}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()[:43]


def order_link(order: Order) -> str | None:
    """Where the receipt's QR code leads: the customer's order page, or for a walk-in the
    private order link (opened by the key printed in the QR code)."""
    from apps.tenancy.models import TenantDomain

    domain = (
        TenantDomain.objects.filter(
            tenant_id=order.tenant_id,
            is_primary=True,
            verification_status=TenantDomain.Verification.VERIFIED,
        )
        .values_list("domain", flat=True)
        .first()
    )
    if domain is None:
        return None
    base = f"{settings.PUBLIC_URL_SCHEME}://{domain}"
    if order.customer_id:
        return f"{base}/account/orders/{order.number}"
    key = receipt_key(order)
    digest = orders.hash_token(key)
    if order.guest_token_hash != digest:
        order.guest_token_hash = digest
        order.save(update_fields=["guest_token_hash", "updated_at"])
    return f"{base}/order/{order.number}?key={key}"


def qr_svg(text: str) -> str:
    """The QR code as inline SVG (reportlab, already a dependency for PDFs)."""
    from reportlab.graphics import renderSVG
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing

    w = QrCodeWidget(text, barLevel="M")
    x0, y0, x1, y1 = w.getBounds()
    size = 120
    d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
    d.add(w)
    svg = renderSVG.drawToString(d)
    return svg[svg.index("<svg") :]
