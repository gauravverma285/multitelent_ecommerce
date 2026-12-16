"""Point of sale: in-store sales rung up by staff (module ``pos``, off until enabled).

A sale is an ``Order`` with channel ``pos``: delivered and paid on the spot, stock reserved and
committed at the shop location in one transaction (the Phase 6 ledger), the tender recorded as
cash, UPI or card (the card terminal is outside the system: no card data is ever entered here).
Coupons work as online. Returns and refunds use the normal order screens."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import PrincipalType, User
from apps.audit import services as audit
from apps.catalog.models import Product, ProductVariant
from apps.inventory import services as inventory
from apps.inventory.models import Location, StockLevel
from apps.orders.models import Order, OrderEvent, OrderLine
from apps.orders.services import _event, _variant_label
from apps.payments.models import Payment
from apps.tax import services as tax

CENT = Decimal("0.01")
MAX_LINES = 100
TENDERS = {"cash": Payment.Method.CASH, "upi": Payment.Method.UPI, "card": Payment.Method.CARD}


class PosError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def module_enabled() -> bool:
    from apps.modules.services import is_module_enabled

    return is_module_enabled("pos")


def require_enabled() -> None:
    if not module_enabled():
        raise PosError("not_found", "Not found.", 404)


def locations() -> list[Location]:
    """Shops staff can sell from: active store locations (any active location if none)."""
    active = Location.objects.filter(is_active=True)
    shops = list(active.filter(type=Location.Type.STORE).order_by("position", "name"))
    return shops or list(active.exclude(type=Location.Type.SELLER).order_by("position", "name"))


def _location(raw: Any) -> Location:
    loc = next((x for x in locations() if str(x.pk) == str(raw)), None)
    if loc is None:
        raise PosError("invalid", "Choose the shop.", 400, {"location": "Choose the shop."})
    return loc


def _stock_at(variant_ids: list[Any], location: Location) -> dict[Any, int]:
    out: dict[Any, int] = {}
    for v, on_hand, reserved in StockLevel.objects.filter(
        variant_id__in=variant_ids, location=location
    ).values_list("variant_id", "on_hand", "reserved"):
        out[v] = out.get(v, 0) + on_hand - reserved
    return out


def find(code: str, location: Location) -> list[dict[str, Any]]:
    """Barcode / SKU exact match first, then name search (store products only)."""
    from django.db.models import Q

    code = (code or "").strip()[:64]
    if not code:
        return []
    base = ProductVariant.objects.select_related("product").filter(
        is_active=True, product__status=Product.Status.ACTIVE, product__seller__isnull=True
    )
    exact = list(base.filter(Q(barcode=code) | Q(sku__iexact=code))[:1])
    rows = exact or list(
        base.filter(Q(product__name__icontains=code) | Q(sku__icontains=code)).order_by(
            "product__name", "sku"
        )[:20]
    )
    stock = _stock_at([v.pk for v in rows], location)
    return [
        {
            "variant": v.pk,
            "product": v.product.name,
            "label": _variant_label(v),
            "sku": v.sku,
            "barcode": v.barcode,
            "price": v.price,
            "track_inventory": v.track_inventory,
            "available": stock.get(v.pk, 0) if v.track_inventory else None,
            "exact": bool(exact),
        }
        for v in rows
    ]


def _lines(raw: Any) -> list[tuple[ProductVariant, int]]:
    if not isinstance(raw, list) or not raw:
        raise PosError("invalid", "Add at least one item.", 400, {"lines": "Add items."})
    if len(raw) > MAX_LINES:
        raise PosError("invalid", f"At most {MAX_LINES} lines.", 400, {"lines": "Too many."})
    wanted: dict[str, int] = {}
    for item in raw:
        try:
            qty = int(item.get("quantity", 1))
            vid = str(item["variant"])
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise PosError("invalid", "Invalid item.", 400, {"lines": "Invalid item."}) from exc
        if not 1 <= qty <= 999:
            raise PosError("invalid", "Quantity 1-999.", 400, {"lines": "Quantity 1-999."})
        wanted[vid] = wanted.get(vid, 0) + qty
    try:
        variants = {
            str(v.pk): v
            for v in ProductVariant.objects.select_related("product").filter(
                pk__in=list(wanted),
                is_active=True,
                product__status=Product.Status.ACTIVE,
                product__seller__isnull=True,  # marketplace sellers fulfil their own orders
            )
        }
    except (ValueError, TypeError, DjangoValidationError) as exc:  # malformed ids
        raise PosError("invalid", "Unknown item.", 400, {"lines": "Unknown item."}) from exc
    missing = [k for k in wanted if k not in variants]
    if missing:
        raise PosError(
            "invalid", "Some items cannot be sold here.", 400, {"lines": "Unknown item."}
        )
    for v in variants.values():
        if v.product.type == Product.Type.BUNDLE:
            raise PosError(
                "invalid",
                f"{v.product.name}: sell bundle items individually at the till.",
                400,
                {"lines": "Bundles are not sold at the till."},
            )
    return [(variants[k], q) for k, q in wanted.items()]


def _customer(data: dict[str, Any]) -> User | None:
    email = str(data.get("customer_email") or "").strip().lower()[:254]
    if not email:
        return None
    customer = User.objects.filter(principal_type=PrincipalType.CUSTOMER, email=email).first()
    if customer is None:
        raise PosError(
            "invalid",
            "No customer account with this email.",
            400,
            {"customer_email": "No customer account with this email."},
        )
    return customer


def quote(data: dict[str, Any]) -> dict[str, Any]:
    """Totals for the till (no stock is touched). Used live while ringing up and at checkout."""
    from apps.promotions import services as promotions

    location = _location(data.get("location"))
    lines = _lines(data.get("lines"))
    customer = _customer(data)
    items, subtotal = [], Decimal("0.00")
    keys = promotions.category_keys([v.product for v, _ in lines])
    for v, q in lines:
        items.append(
            promotions.CartItem(v.pk, v.product_id, keys.get(v.product_id, set()), None, v.price, q)
        )
        subtotal += v.price * q
    code = str(data.get("coupon_code") or "")
    offer = promotions.evaluate(items, subtotal, Decimal("0.00"), customer, code)
    if code and offer.problem:
        raise PosError("coupon_invalid", offer.problem, 400, {"coupon_code": offer.problem})
    stock = _stock_at([v.pk for v, _ in lines], location)
    return {
        "location": location,
        "customer": customer,
        "lines": [
            {
                "variant": v.pk,
                "product": v.product.name,
                "label": _variant_label(v),
                "sku": v.sku,
                "unit_price": v.price,
                "quantity": q,
                "line_total": v.price * q,
                "discount": offer.line_discounts.get(v.pk, Decimal("0.00")),
                "available": stock.get(v.pk, 0) if v.track_inventory else None,
            }
            for v, q in lines
        ],
        "subtotal": subtotal,
        "discount_total": offer.discount,
        "total": subtotal - offer.discount,
        "coupon": (offer.coupon.code or offer.coupon.name)
        if offer.coupon and offer.benefit
        else "",
        "_offer": offer,
        "_variants": lines,
    }


def _money(value: Any, field: str) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        d = Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise PosError("invalid", "Enter an amount.", 400, {field: "Enter an amount."}) from exc
    if not d.is_finite() or d < 0 or d > Decimal("9999999"):
        raise PosError("invalid", "Enter an amount.", 400, {field: "Enter an amount."})
    return d


@transaction.atomic
def sell(actor: User, data: dict[str, Any]) -> tuple[Order, Decimal | None]:
    """Ring up a sale. Returns the order and the change due (cash)."""
    from apps.promotions.services import PromotionError, redeem

    require_enabled()
    tender = TENDERS.get(str(data.get("payment_method") or ""))
    if tender is None:
        raise PosError(
            "invalid", "Choose how the customer paid.", 400, {"payment_method": "Required."}
        )
    reference = re.sub(r"[^A-Za-z0-9 /_-]", "", str(data.get("payment_reference") or ""))[:60]
    q = quote(data)
    total: Decimal = q["total"]
    change: Decimal | None = None
    if tender == Payment.Method.CASH:
        tendered = _money(data.get("cash_tendered"), "cash_tendered")
        if tendered is not None:
            if tendered < total:
                raise PosError(
                    "invalid",
                    f"Cash received is less than the total ({total}).",
                    400,
                    {"cash_tendered": "Less than the total."},
                )
            change = tendered - total
    location: Location = q["location"]
    customer: User | None = q["customer"]
    from apps.pos.shifts import shift_for_sale

    shift = shift_for_sale(data.get("shift"), location.pk)
    missing = tax.missing_rates(list({v.product_id: v.product for v, _ in q["_variants"]}.values()))
    if missing:
        names = ", ".join(p.name for p in missing[:3])
        raise PosError(
            "tax_setup",
            f"Set a GST rate on these products (or their category) first: {names}.",
            409,
        )
    now = timezone.now()
    address = {
        "full_name": location.name,
        "line1": location.address_line1,
        "city": location.city,
        "state": location.state,
        "postal_code": location.postal_code,
        "country": location.country or "IN",
        "phone": location.phone,
    }
    order = Order.objects.create(
        number=inventory.next_number("ORD"),
        channel=Order.Channel.POS,
        location=location,
        pos_shift=shift,
        created_by_id=actor.pk,
        customer=customer,
        email=customer.email if customer else "",
        phone=customer.phone if customer else "",
        status=Order.Status.DELIVERED,
        payment_method=tender,
        payment_status=Order.PaymentStatus.PAID,
        currency=actor.tenant.default_currency if actor.tenant else "INR",
        subtotal=q["subtotal"],
        discount_total=q["discount_total"],
        coupon_code=(q["_offer"].coupon.code if q["_offer"].coupon and q["_offer"].benefit else ""),
        shipping_total=Decimal("0.00"),
        total=total,
        shipping_address=address,
        billing_address=address,
        paid_at=now,
        delivered_at=now,
    )
    for i, (ln, (v, qty)) in enumerate(zip(q["lines"], q["_variants"], strict=True)):
        OrderLine.objects.create(
            order=order,
            product=v.product,
            variant=v,
            product_name=v.product.name,
            variant_label=ln["label"],
            sku=v.sku,
            unit_price=v.price,
            quantity=qty,
            line_total=ln["line_total"],
            discount_amount=ln["discount"],
            shipped_quantity=qty,  # handed over at the till
            requires_shipping=v.product.fulfilment == Product.Fulfilment.PHYSICAL,
            is_downloadable=v.product.is_downloadable,
            position=i,
        )
    try:
        tax.apply_to_order(order)
    except tax.TaxError as exc:
        raise PosError(exc.code, exc.detail, exc.status) from exc
    tax.assign_invoice_number(order)
    offer = q["_offer"]
    if offer.coupon is not None and offer.benefit > 0:
        try:
            redeem(order, offer, customer)
        except PromotionError as exc:
            raise PosError(exc.code, exc.detail, exc.status) from exc
    try:
        for v, qty in sorted(q["_variants"], key=lambda x: str(x[0].pk)):
            inventory.reserve(v, qty, order.number, location=location)
        inventory.commit_reservation(order.number, actor)
    except inventory.InventoryError as exc:
        raise PosError(
            "out_of_stock", f"Not enough stock at {location.name}: {exc.detail}", 409
        ) from exc
    Payment.objects.create(
        order=order,
        method=tender,
        status=Payment.Status.COLLECTED if tender == Payment.Method.CASH else Payment.Status.PAID,
        amount=total,
        currency=order.currency,
        provider_payment_id="",
        paid_at=now,
        failure_reason="",
    )
    tender_note = f" (ref {reference})" if reference else ""
    _event(
        order,
        OrderEvent.Kind.STATUS,
        f"Sold in store at {location.name}; paid by {tender.label.lower()}{tender_note}.",
        to_status=order.status,
    )
    audit.record(
        "pos.sale",
        actor=actor,
        target=order,
        changes={"number": order.number, "total": str(total), "location": location.name},
    )
    return order, change


def recent_sales(location: Location | None = None, limit: int = 50) -> list[Order]:
    qs = Order.objects.filter(channel=Order.Channel.POS).select_related("location")
    if location is not None:
        qs = qs.filter(location=location)
    return list(qs.order_by("-created_at")[:limit])
