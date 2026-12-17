"""Couriers in fulfilment (Phase 13 step 6): book a shipment with a connected courier account,
follow its tracking, handle failed deliveries and parcels returned to the store, and price
shipping at checkout.

Drivers (``apps.integrations.couriers``) only talk to the provider; this module decides what an
answer means for the order. Booking is done in three parts so no provider call holds the order
locked: check and plan under the lock, book with the courier, then record under the lock again.
If recording fails (someone shipped the same items meanwhile), the booking is cancelled at the
courier.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace
from typing import Any

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.integrations import http
from apps.integrations import services as integrations
from apps.integrations.couriers import base
from apps.integrations.couriers.base import (
    Address,
    Booking,
    BookingRequest,
    CourierDriver,
    CourierError,
    CourierRate,
    Item,
    Parcel,
    Tracking,
)
from apps.integrations.couriers.services import PIN, driver_for, parcel_for, parcel_from, usable
from apps.integrations.models import CourierSettings, IntegrationAccount, IntegrationCall
from apps.integrations.services import Connection
from apps.orders import services
from apps.orders.models import Order, OrderEvent, OrderLine, Shipment, ShipmentEvent
from apps.orders.services import OrderError

SS = Shipment.Status
FINAL = {SS.DELIVERED, SS.RTO_DELIVERED, SS.CANCELLED}
PROBLEMS = (SS.DELIVERY_FAILED, SS.RTO_IN_TRANSIT, SS.RTO_DELIVERED)
CENT = Decimal("0.01")
CHECKOUT_SECONDS = 5.0
CHECKOUT_CACHE = 30 * 60
CHECKOUT_FAIL_CACHE = 5 * 60
RECEIVER_PATH = "/api/v1/store/courier-updates"


# ---------------------------------------------------------------------------
# Settings and accounts
# ---------------------------------------------------------------------------
def courier_settings() -> CourierSettings:
    """The store's courier settings, made on first use (two first requests at once both get it)."""
    found = CourierSettings.objects.select_related("default_account").first()
    if found:
        return found
    try:
        with transaction.atomic():
            return CourierSettings.objects.create()
    except IntegrityError:
        return CourierSettings.objects.select_related("default_account").get()


@transaction.atomic
def update_settings(actor: User, data: dict[str, Any]) -> CourierSettings:
    s = courier_settings()
    errors: dict[str, str] = {}
    if "default_account" in data:
        raw = data["default_account"]
        if raw in (None, ""):
            s.default_account = None
        else:
            account = IntegrationAccount.objects.filter(pk=raw, seller__isnull=True).first()
            if account is None or account.provider not in base.driver_codes():
                errors["default_account"] = "Choose one of the store's courier accounts."
            else:
                s.default_account = account
    for name in ("rates_at_checkout", "sellers_may_use_store_courier"):
        if name in data:
            if not isinstance(data[name], bool):
                errors[name] = "Choose yes or no."
            else:
                setattr(s, name, data[name])
    if "checkout_pick" in data:
        if data["checkout_pick"] not in CourierSettings.CheckoutPick.values:
            errors["checkout_pick"] = "Choose cheapest or fastest."
        else:
            s.checkout_pick = data["checkout_pick"]
    if "checkout_margin" in data:
        try:
            margin = Decimal(str(data["checkout_margin"] or "0")).quantize(CENT)
            if not Decimal("0") <= margin <= Decimal("10000"):
                raise ValueError
            s.checkout_margin = margin
        except (ArithmeticError, ValueError):
            errors["checkout_margin"] = "Enter an amount from 0 to 10000."
    if s.rates_at_checkout and s.default_account is None and "rates_at_checkout" not in errors:
        errors["default_account"] = "Choose the account that prices checkout."
    if errors:
        raise OrderError("invalid", "Please fix the highlighted fields.", 400, errors)
    s.save()
    audit.record("orders.courier_settings_updated", actor=actor, target=s, changes={})
    return s


@dataclass(slots=True)
class _Use:
    """An account ready to call, with the pickup location this booking ships from."""

    account: IntegrationAccount
    driver: CourierDriver
    conn: Connection


def _use(account_ref: Any, *, seller: Any = None) -> _Use:
    """The account staff (or a seller) chose. ``"store"`` lets a seller use the store's default
    account, when the store allows it, from the pickup location the store set for the seller."""
    pickup: dict[str, str] = {}
    if seller is not None and account_ref == "store":
        s = courier_settings()
        if not s.sellers_may_use_store_courier or s.default_account is None:
            raise OrderError("not_allowed", "The store does not offer its courier account.", 403)
        if not seller.courier_pickup_location:
            raise OrderError(
                "setup",
                "Ask the store to set your pickup location in its courier account first.",
                409,
            )
        account = s.default_account
        pickup = {
            "pickup_location": seller.courier_pickup_location,
            "pickup_postcode": seller.courier_pickup_postcode,
        }
        offered = integrations.usable_accounts("courier")
    else:
        offered = integrations.usable_accounts("courier", seller=seller)
        account = next((a for a in offered if str(a.pk) == str(account_ref)), None)
        if account is None:
            raise OrderError(
                "invalid",
                "Choose an enabled courier account.",
                400,
                {"account": "Not an enabled courier account."},
            )
    if account.pk not in {a.pk for a in offered}:
        raise OrderError("invalid", "That courier account is not enabled.", 400)
    try:
        usable(account)
        driver = driver_for(account)
    except CourierError as exc:
        raise _order_error(exc) from exc
    conn = integrations.connection(account)
    conn.settings.update(pickup)
    return _Use(account, driver, conn)


def _order_error(exc: Exception) -> OrderError:
    if isinstance(exc, http.ProviderUnreachable):
        return OrderError("unreachable", str(exc), 502)
    assert isinstance(exc, integrations.IntegrationError)
    return OrderError(exc.code, exc.detail, exc.status, getattr(exc, "fields", {}) or {})


def _call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """A driver call, with provider failures turned into order errors staff can read."""
    try:
        return fn(*args, **kwargs)
    except (integrations.IntegrationError, http.ProviderUnreachable) as exc:
        raise _order_error(exc) from exc


# ---------------------------------------------------------------------------
# The parcel and the booking request
# ---------------------------------------------------------------------------
def _share(line: OrderLine, quantity: int) -> Decimal:
    """What the customer paid for ``quantity`` units of ``line`` (after its discount)."""
    return (line.net_total * quantity / line.quantity).quantize(CENT, ROUND_HALF_UP)


def _sized(line: OrderLine) -> Any:
    v = line.variant
    if v is None:
        return SimpleNamespace(weight_grams=None, length_cm=None, width_cm=None, height_cm=None)
    return v


def _cod_amount(order: Order, lines: dict[str, OrderLine], todo: dict[str, int]) -> Decimal:
    """Cash for the courier to collect: nothing on prepaid orders; on cash-on-delivery orders the
    parcel's items, or everything still owed when this parcel completes the order."""
    if not (
        order.payment_method == Order.PaymentMethod.COD
        and order.payment_status == Order.PaymentStatus.COD_PENDING
    ):
        return Decimal("0.00")
    completes = all(ln.to_ship - todo.get(k, 0) == 0 for k, ln in lines.items())
    if not completes:
        return sum((_share(lines[k], q) for k, q in todo.items()), Decimal("0.00"))
    earlier = sum(
        (s.cod_amount for s in order.shipments.exclude(status=SS.CANCELLED)), Decimal("0.00")
    )
    return max(order.amount_due - earlier, Decimal("0.00"))


def _address(order: Order) -> Address:
    a = order.shipping_address or {}
    line2 = ", ".join(str(p) for p in (a.get("line2"), a.get("landmark")) if p)
    return Address(
        name=str(a.get("full_name") or ""),
        phone=str(a.get("phone") or order.phone or ""),
        line1=str(a.get("line1") or ""),
        line2=line2,
        city=str(a.get("city") or ""),
        state=str(a.get("state") or ""),
        postal_code=str(a.get("postal_code") or ""),
        country=str(a.get("country") or "IN"),
        email=order.email,
    )


@dataclass(slots=True)
class _Plan:
    use: _Use
    todo: dict[str, int]
    request: BookingRequest


def _plan(order: Order, use: _Use, data: dict[str, Any], *, seller: Any = None) -> _Plan:
    """Check the order and work out the parcel. Call with the order locked."""
    services.check_shippable(order)
    raw = data.get("lines")
    if seller is not None:
        own = {str(pk) for pk in order.lines.filter(seller=seller).values_list("pk", flat=True)}
        if raw and any(str(k) not in own for k in raw):
            raise OrderError("invalid", "You can only ship your own items.", 400)
        if not raw:
            raw = {
                str(ln.pk): ln.to_ship
                for ln in order.lines.filter(seller=seller, requires_shipping=True)
                if ln.to_ship > 0
            }
    lines, todo = services.shipment_lines(order, raw)
    errors: dict[str, str] = {}
    default = parcel_for(
        [(_sized(lines[k]), q) for k, q in todo.items()], use.driver.parcel_defaults(use.conn)
    )
    parcel = parcel_from(data, default, errors)
    to = _address(order)
    if not PIN.match(to.postal_code):
        errors["address"] = "The delivery address has no valid 6-digit PIN code."
    if errors:
        raise OrderError("invalid", "Please fix the highlighted fields.", 400, errors)
    cod = _cod_amount(order, lines, todo)
    value = sum((_share(lines[k], q) for k, q in todo.items()), Decimal("0.00"))
    request = BookingRequest(
        reference=services.next_shipment_number(order),
        ordered_at=order.created_at,
        deliver_to=to,
        items=tuple(
            Item(
                name=lines[k].product_name[:200],
                sku=lines[k].sku,
                units=q,
                unit_price=(lines[k].net_total / lines[k].quantity).quantize(CENT, ROUND_HALF_UP),
                hsn=lines[k].hsn_code,
            )
            for k, q in todo.items()
        ),
        parcel=parcel,
        cod=cod > 0,
        value=cod if cod > 0 else value,
        courier_code=str(data.get("courier_code") or "")[:40],
    )
    return _Plan(use, todo, request)


def _locked(order: Order) -> Order:
    return Order.objects.select_for_update().get(pk=order.pk)


def order_rates(order: Order, data: dict[str, Any], *, seller: Any = None) -> dict[str, Any]:
    """Live rates for shipping (part of) an order with one account, and the parcel used."""
    use = _use(data.get("account"), seller=seller)
    with transaction.atomic():
        plan = _plan(_locked(order), use, data, seller=seller)
    req = plan.request
    rates = _call(
        use.driver.serviceability,
        use.conn,
        pickup_postcode=_call(use.driver.pickup_postcode, use.conn),
        delivery_postcode=req.deliver_to.postal_code,
        parcel=req.parcel,
        cod=req.cod,
        value=req.value,
    )
    return {
        "rates": rates,
        "parcel": req.parcel,
        "cod_amount": req.value if req.cod else Decimal("0.00"),
        "value": req.value,
    }


def _booking(shipment: Shipment) -> Booking:
    return Booking(
        provider_shipment_id=shipment.provider_shipment_id,
        awb=shipment.tracking_number,
        courier_name=shipment.carrier,
        courier_code=shipment.courier_code,
        provider_order_id=shipment.provider_order_id,
        pickup_scheduled_for=shipment.pickup_scheduled_for,
    )


def book(actor: User, order: Order, data: dict[str, Any], *, seller: Any = None) -> Shipment:
    """Book a courier for (part of) the order; request the pickup unless ``pickup`` is false."""
    use = _use(data.get("account"), seller=seller)
    with transaction.atomic():
        plan = _plan(_locked(order), use, data, seller=seller)
    charge = None
    if plan.request.courier_code and data.get("charge") not in (None, ""):
        with contextlib.suppress(ArithmeticError, ValueError):
            charge = Decimal(str(data["charge"])).quantize(CENT)
    booking: Booking = _call(use.driver.create_shipment, use.conn, plan.request)
    try:
        with transaction.atomic():
            locked = _locked(order)
            services.check_shippable(locked)
            lines, todo = services.shipment_lines(locked, plan.todo)
            shipment = services.record_shipment(
                actor,
                locked,
                lines,
                todo,
                {
                    "status": SS.PENDING_PICKUP,
                    "carrier": booking.courier_name[:80],
                    "tracking_number": booking.awb[:80],
                    "courier_account": use.account,
                    "provider": use.account.provider,
                    "provider_shipment_id": booking.provider_shipment_id[:80],
                    "provider_order_id": booking.provider_order_id[:80],
                    "courier_code": booking.courier_code[:40],
                    "courier_charge": charge,
                    "cod_amount": plan.request.value if plan.request.cod else Decimal("0.00"),
                    "pickup_scheduled_for": booking.pickup_scheduled_for,
                    "pickup_location": str(use.conn.settings.get("pickup_location") or "")[:100],
                },
                f"Shipment {{number}} booked with {booking.courier_name or use.account.label}"
                f"{f', AWB {booking.awb}' if booking.awb else ''}.",
            )
    except (OrderError, IntegrityError):
        # Someone shipped these items meanwhile: do not leave a booking nobody tracks.
        with contextlib.suppress(integrations.IntegrationError, http.ProviderUnreachable):
            use.driver.cancel(use.conn, booking)
        raise
    if data.get("pickup", True) is not False and shipment.pickup_scheduled_for is None:
        with contextlib.suppress(OrderError):
            request_pickup(actor, shipment, quiet=True)
    return shipment


def _shipment_use(shipment: Shipment) -> _Use:
    account = shipment.courier_account
    if account is None:
        raise OrderError("not_courier", "This shipment was not booked with a courier.", 409)
    try:
        driver = driver_for(account)
    except CourierError as exc:
        raise _order_error(exc) from exc
    conn = integrations.connection(account)
    if shipment.pickup_location:
        conn.settings["pickup_location"] = shipment.pickup_location
    return _Use(account, driver, conn)


def _internal(shipment: Shipment, message: str, actor: User | None = None) -> None:
    services._event(shipment.order, OrderEvent.Kind.SHIPMENT, message, actor=actor, internal=True)


def request_pickup(actor: User | None, shipment: Shipment, *, quiet: bool = False) -> Shipment:
    """Ask the courier to collect the parcel. ``quiet``: a refusal becomes a staff-only note."""
    if shipment.status != SS.PENDING_PICKUP:
        raise OrderError("bad_status", "The courier has already collected this parcel.", 409)
    use = _shipment_use(shipment)
    try:
        when = _call(use.driver.schedule_pickup, use.conn, _booking(shipment))
    except OrderError as exc:
        if quiet:
            _internal(shipment, f"Pickup for {shipment.number} not requested: {exc.detail}", actor)
        raise
    shipment.pickup_scheduled_for = when or shipment.pickup_scheduled_for
    shipment.save(update_fields=["pickup_scheduled_for", "updated_at"])
    when_text = timezone.localtime(when).strftime("%d %b %Y %H:%M") if when else "the next slot"
    _internal(shipment, f"Pickup requested for {shipment.number}: {when_text}.", actor)
    return shipment


def label(shipment: Shipment) -> str:
    """The courier's printable label, fetched once and kept."""
    if shipment.label_url:
        return shipment.label_url
    use = _shipment_use(shipment)
    url = _call(use.driver.label, use.conn, _booking(shipment))
    shipment.label_url = url[:500]
    shipment.save(update_fields=["label_url", "updated_at"])
    return shipment.label_url


def _undo(actor: User | None, shipment: Shipment, message: str) -> Shipment:
    """The parcel will not go: its items can be shipped again. Call inside a transaction."""
    order = _locked(shipment.order)
    shipment = Shipment.objects.select_for_update().get(pk=shipment.pk)
    for sl in shipment.lines.select_related("order_line"):
        OrderLine.objects.filter(pk=sl.order_line_id).update(
            shipped_quantity=F("shipped_quantity") - sl.quantity
        )
    shipment.status, shipment.cancelled_at = SS.CANCELLED, timezone.now()
    shipment.save(update_fields=["status", "cancelled_at", "updated_at"])
    previous = order.status
    if order.status in (
        Order.Status.SHIPPED,
        Order.Status.PARTIALLY_FULFILLED,
        Order.Status.OUT_FOR_DELIVERY,
    ):
        active = order.shipments.exclude(status=SS.CANCELLED).exists()
        order.status = Order.Status.PARTIALLY_FULFILLED if active else Order.Status.PACKED
        order.save(update_fields=["status", "updated_at"])
    from apps.marketplace.models import SellerOrder

    SellerOrder.objects.filter(shipment=shipment).update(
        status=SellerOrder.Status.PACKED, shipment=None, dispatched_at=None
    )
    services._event(
        order,
        OrderEvent.Kind.SHIPMENT,
        message,
        actor=actor,
        from_status=previous if previous != order.status else "",
        to_status=order.status if previous != order.status else "",
    )
    return shipment


def cancel_booking(actor: User | None, shipment: Shipment) -> Shipment:
    """Cancel a booking the courier has not collected yet; its items can be shipped again."""
    if shipment.status != SS.PENDING_PICKUP:
        raise OrderError(
            "bad_status", "Only a booking the courier has not collected can be cancelled.", 409
        )
    use = _shipment_use(shipment)
    _call(use.driver.cancel, use.conn, _booking(shipment))
    with transaction.atomic():
        shipment = _undo(actor, shipment, f"Shipment {shipment.number} cancelled.")
    audit.record(
        "orders.courier_cancelled",
        actor=actor,
        target=shipment.order,
        changes={"shipment": shipment.number},
    )
    return shipment


# ---------------------------------------------------------------------------
# Tracking
# ---------------------------------------------------------------------------
_MESSAGES = {
    SS.SHIPPED: "Shipment {n} was picked up by the courier.",
    SS.IN_TRANSIT: "Shipment {n} is on its way.",
    SS.DELIVERY_FAILED: "Shipment {n}: the courier could not deliver it{why}.",
    SS.RTO_IN_TRANSIT: "Shipment {n} is being returned to the store.",
    SS.RTO_DELIVERED: "Shipment {n} was returned to the store.",
}


def _key(e: base.TrackingEvent) -> str:
    raw = f"{e.at.isoformat() if e.at else ''}|{e.code}|{e.text}|{e.location}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _store_events(shipment: Shipment, tracking: Tracking, source: str) -> int:
    known = set(shipment.tracking.values_list("key", flat=True))
    rows = []
    for e in tracking.events:
        key = _key(e)
        if key in known:
            continue
        known.add(key)
        rows.append(
            ShipmentEvent(
                tenant_id=shipment.tenant_id,
                shipment=shipment,
                at=e.at,
                location=e.location[:200],
                code=e.code[:40],
                text=e.text[:300],
                status=e.status or "",
                source=source,
                key=key,
            )
        )
    ShipmentEvent.objects.bulk_create(rows, ignore_conflicts=True)
    return len(rows)


def apply_tracking(shipment: Shipment, tracking: Tracking, source: str) -> Shipment:
    """Store the courier's scans and move the shipment (and the order) on. Final statuses
    (delivered, returned, cancelled) never change; unknown statuses only add scans."""
    with transaction.atomic():
        shipment = Shipment.objects.select_for_update().select_related("order").get(pk=shipment.pk)
        _store_events(shipment, tracking, source)
        shipment.provider_status = (tracking.provider_status or shipment.provider_status)[:120]
        shipment.last_tracked_at = timezone.now()
        shipment.save(update_fields=["provider_status", "last_tracked_at", "updated_at"])
    new = tracking.status
    if new is None or new == shipment.status or shipment.status in FINAL:
        return shipment
    if new == SS.PENDING_PICKUP:
        return shipment  # never back to "awaiting pickup" once collected
    if new == SS.CANCELLED:
        if shipment.status == SS.PENDING_PICKUP:
            with transaction.atomic():
                return _undo(None, shipment, f"The courier cancelled shipment {shipment.number}.")
        return shipment
    if new in (SS.DELIVERED, SS.OUT_FOR_DELIVERY):
        try:
            with transaction.atomic():
                return services.update_shipment(None, shipment, new)
        except OrderError as exc:
            # e.g. a balance still due before dispatch: the parcel's status is the courier's,
            # the order waits for staff.
            Shipment.objects.filter(pk=shipment.pk).update(status=new)
            _internal(shipment, f"Courier update for {shipment.number}: {exc.detail}")
            shipment.status = new
            return shipment
    with transaction.atomic():
        order = _locked(shipment.order)
        shipment.status = new
        shipment.save(update_fields=["status", "updated_at"])
        if (
            order.status == Order.Status.OUT_FOR_DELIVERY
            and not order.shipments.filter(status=SS.OUT_FOR_DELIVERY).exists()
        ):
            order.status = Order.Status.SHIPPED
            order.save(update_fields=["status", "updated_at"])
        latest = next((e.text for e in reversed(tracking.events) if e.text), "")
        why = (
            f" ({latest or tracking.provider_status})"
            if (latest or tracking.provider_status)
            else ""
        )
        services._event(
            order,
            OrderEvent.Kind.SHIPMENT,
            _MESSAGES[new].format(n=shipment.number, why=why[:200]),
        )
        if new == SS.DELIVERY_FAILED:
            from apps.whatsapp.services import on_delivery_failed

            on_delivery_failed(shipment)
    return shipment


def track(shipment: Shipment) -> bool:
    """Ask the courier for the latest status (polling). False when the courier did not answer."""
    if shipment.courier_account is None or not shipment.tracking_number:
        return False
    try:
        use = _shipment_use(shipment)
        tracking = use.driver.track(use.conn, shipment.tracking_number)
    except (OrderError, integrations.IntegrationError, http.ProviderUnreachable):
        Shipment.objects.filter(pk=shipment.pk).update(last_tracked_at=timezone.now())
        return False
    apply_tracking(shipment, tracking, ShipmentEvent.Source.POLL)
    return True


def track_open(limit: int = 200) -> int:
    """Poll courier shipments that are not final and were not updated in the last 90 minutes
    (current store)."""
    stale = timezone.now() - timedelta(minutes=90)
    due = (
        Shipment.objects.filter(courier_account__isnull=False)
        .exclude(status__in=FINAL)
        .exclude(last_tracked_at__gte=stale)
        .select_related("courier_account", "order")
        .order_by(F("last_tracked_at").asc(nulls_first=True))[:limit]
    )
    return sum(1 for s in list(due) if track(s))


def receive_update(body: bytes, token: str) -> str:
    """A courier's push update for the current store, authenticated by the account's token."""
    candidates = IntegrationAccount.objects.filter(provider__in=base.driver_codes())
    account = next(
        (a for a in candidates if token and hmac.compare_digest(a.callback_token, token)), None
    )
    if account is None:
        raise OrderError("unauthorized", "Unknown courier token.", 401)
    driver = driver_for(account)
    started = timezone.now()
    try:
        tracking = driver.parse_webhook(body)
    except CourierError as exc:
        _log_in(account, started, 400, exc.detail)
        raise OrderError(exc.code, exc.detail, 400) from exc
    matches = Shipment.objects.filter(courier_account=account, tracking_number=tracking.awb)
    shipment = (
        matches.exclude(status=SS.CANCELLED).order_by("-created_at").first()
        or matches.order_by("-created_at").first()
    )
    _log_in(account, started, 200, "")
    if shipment is None:
        return "ignored"  # e.g. the provider's test call, or a parcel booked elsewhere
    apply_tracking(shipment, tracking, ShipmentEvent.Source.WEBHOOK)
    return "applied"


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


# ---------------------------------------------------------------------------
# Delivery problems
# ---------------------------------------------------------------------------
def problems() -> Any:
    return (
        Shipment.objects.filter(status__in=PROBLEMS, rto_received_at__isnull=True)
        .select_related("order", "courier_account")
        .prefetch_related("tracking")
        .order_by("-updated_at")
    )


def ndr_action(actor: User, shipment: Shipment, action: str, comment: str = "") -> Shipment:
    """After a failed delivery: ask the courier to try again, or to return the parcel."""
    if action not in base.NDR_ACTIONS:
        raise OrderError("invalid", "Choose reattempt or return.", 400, {"action": "?"})
    if shipment.status != SS.DELIVERY_FAILED:
        raise OrderError("bad_status", "This parcel has no failed delivery to act on.", 409)
    use = _shipment_use(shipment)
    note = " ".join(str(comment or "").split())[:200]
    _call(use.driver.ndr_action, use.conn, shipment.tracking_number, action, note)
    text = (
        "Asked the courier to deliver again"
        if action == "reattempt"
        else "Asked the courier to return it"
    )
    ShipmentEvent.objects.create(
        shipment=shipment,
        at=timezone.now(),
        text=f"{text}{f': {note}' if note else ''}."[:300],
        source=ShipmentEvent.Source.STAFF,
        key=hashlib.sha256(f"staff|{timezone.now().isoformat()}|{action}".encode()).hexdigest(),
    )
    _internal(shipment, f"{text} ({shipment.number}).", actor)
    return shipment


@transaction.atomic
def receive_returned(actor: User, shipment: Shipment, restock: bool = True) -> Shipment:
    """A parcel the courier brought back is in the store: count its items as returned and put
    them back in stock (``restock``). Refunds stay a separate staff decision."""
    shipment = Shipment.objects.select_for_update().get(pk=shipment.pk)
    if shipment.status != SS.RTO_DELIVERED or shipment.rto_received_at is not None:
        raise OrderError(
            "bad_status", "Only a parcel returned by the courier can be received.", 409
        )
    order = _locked(shipment.order)
    for sl in shipment.lines.select_related("order_line__variant"):
        ln = OrderLine.objects.select_for_update().get(pk=sl.order_line_id)
        if restock and ln.variant is not None:
            for variant, qty in services._stock_items([(ln.variant, sl.quantity)]):
                services.inventory.restock(
                    order.number, variant.pk, qty, actor=actor, reason="courier_return"
                )
        ln.returned_quantity = min(ln.returned_quantity + sl.quantity, ln.quantity)
        ln.save(update_fields=["returned_quantity", "updated_at"])
    shipment.rto_received_at = timezone.now()
    shipment.save(update_fields=["rto_received_at", "updated_at"])
    if not order.lines.filter(
        requires_shipping=True, returned_quantity__lt=F("quantity") - F("cancelled_quantity")
    ).exists():
        previous = order.status
        order.status = Order.Status.RETURNED
        order.save(update_fields=["status", "updated_at"])
        services._event(
            order,
            OrderEvent.Kind.STATUS,
            "All items came back.",
            actor=actor,
            from_status=previous,
            to_status=order.status,
        )
    services._event(
        order,
        OrderEvent.Kind.RETURN,
        f"Shipment {shipment.number} came back from the courier"
        f"{' and was restocked' if restock else ''}.",
        actor=actor,
        internal=True,
    )
    return shipment


# ---------------------------------------------------------------------------
# Checkout
# ---------------------------------------------------------------------------
_FAILED = "-"


def checkout_rate(
    address: dict[str, Any] | None, items: list[tuple[Any, int]], value: Decimal
) -> Decimal | None:
    """The courier fee for a cart (store setting, off by default), or None to use the flat fee.

    ``items`` are (variant, quantity) of physical products. Answers are cached for 30 minutes
    (5 after a failure) and each provider call is limited to 5 seconds, so checkout never waits
    on a slow courier."""
    if not address:
        return None
    pin = str(address.get("postal_code") or "").strip()
    if not PIN.match(pin) or not items:
        return None
    s = CourierSettings.objects.select_related("default_account").first()
    if s is None or not s.rates_at_checkout or s.default_account is None:
        return None
    account = s.default_account
    if account.pk not in {a.pk for a in integrations.usable_accounts("courier")}:
        return None
    try:
        driver = driver_for(account)
        conn = integrations.connection(account)
        parcel: Parcel = parcel_for(items, driver.parcel_defaults(conn))
    except (integrations.IntegrationError, http.ProviderUnreachable):
        return None
    key = (
        "courier-rate:"
        + hashlib.sha256(
            f"{account.tenant_id}|{account.pk}|{account.updated_at.timestamp()}|{pin}|{parcel}|"
            f"{int(value)}|{s.checkout_pick}".encode()
        ).hexdigest()
    )
    cached = cache.get(key)
    if cached is None:
        try:
            with http.time_limit(CHECKOUT_SECONDS):
                rates = driver.serviceability(
                    conn,
                    pickup_postcode=driver.pickup_postcode(conn),
                    delivery_postcode=pin,
                    parcel=parcel,
                    cod=False,
                    value=value,
                )
            best = _pick(rates, s.checkout_pick)
            cached = str(best.charge) if best else _FAILED
            cache.set(key, cached, CHECKOUT_CACHE if best else CHECKOUT_FAIL_CACHE)
        except (integrations.IntegrationError, http.ProviderUnreachable):
            cache.set(key, _FAILED, CHECKOUT_FAIL_CACHE)
            return None
    if cached == _FAILED:
        return None
    return (Decimal(cached) + s.checkout_margin).quantize(CENT)


def _pick(rates: list[CourierRate], how: str) -> CourierRate | None:
    if not rates:
        return None
    if how == CourierSettings.CheckoutPick.FASTEST:
        return min(rates, key=lambda r: (r.estimated_days or 99, r.charge))
    return min(rates, key=lambda r: (r.charge, r.estimated_days or 99))
