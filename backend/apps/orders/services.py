"""Cart, checkout, payments orchestration, fulfilment, cancellation, returns, refunds, reviews.

Money and stock rules:
* Prices are always recomputed server-side from the catalog; the client never sends prices.
* Stock is reserved at checkout with the oversell-proof Phase 6 reservations, committed when
  the order is paid (or immediately for COD), released when an unpaid order expires, and put
  back (restocked) on cancellation or received returns.
* An order is marked paid only after the gateway signature is verified server-side.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Prefetch, Q, Sum
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.catalog.attributes import AttributeValueError, clean_text
from apps.catalog.models import Product, ProductFile, ProductMedia, ProductVariant
from apps.customers.models import Address
from apps.customers.services import CustomerDataError, clean_address
from apps.inventory import services as inventory
from apps.orders.models import (
    Cart,
    CartLine,
    CheckoutSettings,
    Order,
    OrderEvent,
    OrderInstallment,
    OrderLine,
    ReturnLine,
    ReturnRequest,
    Review,
    Shipment,
    ShipmentLine,
)
from apps.payments import services as payments
from apps.payments.gateway import GatewayError, verify_checkout_signature, verify_webhook_signature
from apps.payments.models import Payment, Refund, WebhookEvent
from apps.tax import services as tax
from core.tenant_context import current_tenant, require_tenant_id

MAX_CART_LINES = 50
MAX_LINE_QUANTITY = 99
RETURN_REASONS = {
    "damaged": "Arrived damaged",
    "wrong_item": "Wrong item",
    "not_as_described": "Not as described",
    "size_fit": "Size or fit",
    "changed_mind": "Changed my mind",
    "other": "Other",
}


class OrderError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def _text(value: Any, field: str, *, max_length: int, multiline: bool = False) -> str:
    try:
        return clean_text(
            value if value is not None else "", max_length=max_length, multiline=multiline
        )
    except AttributeValueError as exc:
        raise OrderError("invalid", exc.message, 400, {field: exc.message}) from exc


def _event(
    order: Order,
    kind: str,
    message: str,
    *,
    actor: User | None = None,
    internal: bool = False,
    from_status: str = "",
    to_status: str = "",
    push: str | None = None,
) -> None:
    """Add a timeline event. Customer-visible status changes are also pushed to the customer's
    app; ``push`` names the category for other events worth a push (return decisions, refunds)."""
    event = OrderEvent.objects.create(
        order=order,
        kind=kind,
        message=message[:500],
        is_internal=internal,
        from_status=from_status,
        to_status=to_status,
        created_by_id=actor.pk if actor else None,
    )
    from apps.loyalty.services import on_order_event as loyalty_order_event
    from apps.notifications.push import on_order_event
    from apps.webhooks.events import on_order_event as webhook_order_event
    from apps.whatsapp.services import on_order_event as whatsapp_order_event

    on_order_event(order, event, push)
    webhook_order_event(order, event)
    whatsapp_order_event(order, event)
    loyalty_order_event(order, event)
    from apps.referrals.services import on_order_event as referral_order_event

    referral_order_event(order, event)


def checkout_settings() -> CheckoutSettings:
    obj = CheckoutSettings.objects.first()
    if obj is None:
        CheckoutSettings.objects.bulk_create(
            [CheckoutSettings(tenant_id=require_tenant_id())], ignore_conflicts=True
        )
        obj = CheckoutSettings.objects.get()
    return obj


@transaction.atomic
def update_checkout_settings(actor: User, data: dict[str, Any]) -> CheckoutSettings:
    s = checkout_settings()
    errors: dict[str, str] = {}
    for field in ("shipping_fee", "free_shipping_threshold"):
        if field in data:
            raw = data[field]
            if raw in (None, "") and field == "free_shipping_threshold":
                s.free_shipping_threshold = None
                continue
            try:
                d = Decimal(str(raw))
                if not d.is_finite() or d < 0 or d > Decimal("9999999.99"):
                    raise ValueError
                setattr(s, field, d.quantize(Decimal("0.01")))
            except (ValueError, ArithmeticError):
                errors[field] = "Use a positive amount."
    if "return_window_days" in data:
        days = data["return_window_days"]
        if not isinstance(days, int) or not 0 <= days <= 90:
            errors["return_window_days"] = "Between 0 and 90 days."
        else:
            s.return_window_days = days
    if "allow_guest_checkout" in data:
        s.allow_guest_checkout = bool(data["allow_guest_checkout"])
    if "allow_exchanges" in data:
        s.allow_exchanges = bool(data["allow_exchanges"])
    if "balance_due" in data:
        if data["balance_due"] not in CheckoutSettings.BalanceDue.values:
            errors["balance_due"] = "Choose before dispatch or on delivery."
        else:
            s.balance_due = data["balance_due"]
    if "payment_link_hours" in data:
        hours = data["payment_link_hours"]
        if not isinstance(hours, int) or not 1 <= hours <= 720:
            errors["payment_link_hours"] = "Between 1 and 720 hours."
        else:
            s.payment_link_hours = hours
    if "guest_cod_limit" in data:
        try:
            limit = Decimal(str(data["guest_cod_limit"]))
            if not limit.is_finite() or limit < 0 or limit > Decimal("9999999.99"):
                raise ValueError
            s.guest_cod_limit = limit.quantize(Decimal("0.01"))
        except (ValueError, ArithmeticError):
            errors["guest_cod_limit"] = "Use 0 or a positive amount."
    if errors:
        raise OrderError("invalid", "Please fix the highlighted fields.", 400, errors)
    s.save()
    audit.record("orders.checkout_settings_updated", actor=actor, target=s)
    return s


# ---------------------------------------------------------------------------
# Cart
# ---------------------------------------------------------------------------
def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_cart_token() -> str:
    return secrets.token_urlsafe(32)


def find_cart(customer: User | None, token: str | None) -> Cart | None:
    if customer is not None:
        return Cart.objects.filter(customer=customer).first()
    if token and 20 <= len(token) <= 100:
        return Cart.objects.filter(token_hash=hash_token(token), customer__isnull=True).first()
    return None


@transaction.atomic
def get_or_create_cart(customer: User | None, token: str | None) -> tuple[Cart, str | None]:
    """Returns the cart and, for a new guest cart, the token to set in the cookie."""
    cart = find_cart(customer, token)
    if cart is not None:
        return cart, None
    if customer is not None:
        Cart.objects.bulk_create(
            [Cart(customer=customer, tenant_id=customer.tenant_id)], ignore_conflicts=True
        )
        return Cart.objects.get(customer=customer), None
    raw = new_cart_token()
    return Cart.objects.create(token_hash=hash_token(raw)), raw


@transaction.atomic
def merge_guest_cart(customer: User, token: str | None) -> Cart | None:
    """After sign-in: move the guest cart's lines into the customer's cart (quantities add up)."""
    guest = find_cart(None, token)
    if guest is None:
        return None
    cart, _ = get_or_create_cart(customer, None)
    for line in guest.lines.all():
        _merge_line(cart, line.variant_id, line.quantity, line.customization)
    if guest.coupon_code and not cart.coupon_code:  # the code entered as a guest carries over
        cart.coupon_code = guest.coupon_code
        cart.save(update_fields=["coupon_code", "updated_at"])
    guest.delete()
    return cart


def set_coupon(cart: Cart, code: str) -> dict[str, Any]:
    """Apply (or with an empty code, remove) a coupon code. Refused when it does not apply."""
    from apps.promotions.services import normalise_code

    code = normalise_code(code)
    previous = cart.coupon_code
    cart.coupon_code = code
    if code:
        priced = price_cart(cart)
        if priced["coupon_problem"] or priced["coupon"] is None:
            cart.coupon_code = previous
            raise OrderError(
                "coupon_invalid",
                priced["coupon_problem"] or "This code does not apply.",
                400,
                {"code": priced["coupon_problem"] or "This code does not apply."},
            )
    cart.save(update_fields=["coupon_code", "updated_at"])
    return {"code": code}


def _visible_variant(variant_id: Any) -> ProductVariant | None:
    from apps.catalog.api import visible_categories, visible_products

    try:
        variant = ProductVariant.objects.select_related("product").get(
            pk=variant_id, is_active=True
        )
    except (ProductVariant.DoesNotExist, ValueError, TypeError, ValidationError):
        return None
    if not visible_products(visible_categories()).filter(pk=variant.product_id).exists():
        return None
    return variant


def _clean_customization(product: Product, raw: Any) -> dict[str, str]:
    fields = list(product.customization_fields.all()) if product.is_customizable else []
    if not fields:
        if raw:
            raise OrderError(
                "invalid",
                "This product cannot be personalised.",
                400,
                {"customization": "Not allowed."},
            )
        return {}
    raw = raw if isinstance(raw, dict) else {}
    unknown = set(raw) - {str(f.pk) for f in fields}
    if unknown:
        raise OrderError(
            "invalid", "Unknown personalisation field.", 400, {"customization": "Unknown field."}
        )
    out: dict[str, str] = {}
    errors: dict[str, str] = {}
    for f in fields:
        value = raw.get(str(f.pk), "")
        try:
            value = clean_text(
                value if isinstance(value, str) else "",
                max_length=f.max_length,
                multiline=f.kind == "textarea",
            )
        except AttributeValueError as exc:
            errors[f"customization.{f.pk}"] = exc.message
            continue
        if f.is_required and not value:
            errors[f"customization.{f.pk}"] = f"{f.label} is required."
        if value:
            out[str(f.pk)] = value
    if errors:
        raise OrderError("invalid", "Please complete the personalisation.", 400, errors)
    return out


def _merge_line(
    cart: Cart, variant_id: Any, quantity: int, customization: dict[str, str]
) -> CartLine:
    existing = next(
        (
            ln
            for ln in cart.lines.select_for_update()
            if ln.variant_id == variant_id and ln.customization == customization
        ),
        None,
    )
    if existing:
        existing.quantity = min(MAX_LINE_QUANTITY, existing.quantity + quantity)
        existing.save(update_fields=["quantity", "updated_at"])
        return existing
    if cart.lines.count() >= MAX_CART_LINES:
        raise OrderError(
            "cart_full", f"A cart can hold up to {MAX_CART_LINES} different items.", 409
        )
    return CartLine.objects.create(
        cart=cart,
        variant_id=variant_id,
        quantity=min(quantity, MAX_LINE_QUANTITY),
        customization=customization,
        tenant_id=cart.tenant_id,
    )


@transaction.atomic
def add_to_cart(cart: Cart, variant_id: Any, quantity: Any, customization: Any) -> CartLine:
    if not isinstance(quantity, int) or not 1 <= quantity <= MAX_LINE_QUANTITY:
        raise OrderError(
            "invalid", "Choose a quantity between 1 and 99.", 400, {"quantity": "1 to 99."}
        )
    variant = _visible_variant(variant_id)
    if variant is None:
        raise OrderError("unavailable", "This product is not available.", 404)
    clean = _clean_customization(variant.product, customization)
    return _merge_line(cart, variant.pk, quantity, clean)


@transaction.atomic
def set_quantity(cart: Cart, line_id: Any, quantity: Any) -> None:
    line = cart.lines.filter(pk=line_id).first()
    if line is None:
        raise OrderError("not_found", "Item not found in your cart.", 404)
    if not isinstance(quantity, int) or not 0 <= quantity <= MAX_LINE_QUANTITY:
        raise OrderError(
            "invalid", "Choose a quantity between 0 and 99.", 400, {"quantity": "0 to 99."}
        )
    if quantity == 0:
        line.delete()
    else:
        line.quantity = quantity
        line.save(update_fields=["quantity", "updated_at"])


def _variant_label(v: ProductVariant) -> str:
    return " / ".join(str(x) for x in (v.options or {}).values())


def price_cart(cart: Cart, address: dict[str, Any] | None = None) -> dict[str, Any]:
    """Live prices and availability. ``problems`` lists lines that cannot be bought now."""
    from apps.catalog.api import product_availability, visible_categories, visible_products

    media = ProductMedia.objects.select_related("asset")
    lines = list(
        cart.lines.select_related("variant__product")
        .prefetch_related(
            Prefetch("variant__media", queryset=media),
            Prefetch("variant__product__media", queryset=media),
        )
        .order_by("created_at")
    )
    products = {ln.variant.product_id for ln in lines}
    visible = {
        p.pk: p
        for p in visible_products(visible_categories())
        .filter(pk__in=products)
        .prefetch_related(
            "variants", "bundle_items__variant", "customization_fields", "category_links"
        )
    }
    stock = product_availability(list(visible.values()))
    s = checkout_settings()
    out_lines, problems = [], []
    subtotal = Decimal("0.00")
    for ln in lines:
        v = ln.variant
        product = visible.get(v.product_id)
        status = "ok"
        if product is None or not v.is_active:
            status = "unavailable"
        else:
            p_stock = stock[product.pk]
            av = p_stock["variants"].get(v.pk)
            avail = (
                p_stock["status"]
                if product.type == Product.Type.BUNDLE
                else (av.status if av else "out_of_stock")
            )
            if avail == "out_of_stock":
                status = "out_of_stock"
        labels = {str(f.pk): f.label for f in product.customization_fields.all()} if product else {}
        line_total = v.price * ln.quantity
        if status == "ok":
            subtotal += line_total
        else:
            problems.append({"line": str(ln.pk), "problem": status})
        out_lines.append(
            {
                "id": ln.pk,
                "variant": v.pk,
                "product_slug": v.product.slug,
                "product_name": v.product.name,
                "variant_label": _variant_label(v),
                "sku": v.sku,
                "unit_price": v.price,
                "quantity": ln.quantity,
                "line_total": line_total,
                "status": status,
                "customization": [
                    {"label": labels.get(k, "Personalisation"), "value": val}
                    for k, val in (ln.customization or {}).items()
                ],
                "image_url": _first_image(v),
            }
        )
    shipping = Decimal("0.00")
    if subtotal > 0 and any(ln["status"] == "ok" for ln in out_lines):
        needs_shipping = any(
            visible[ln.variant.product_id].fulfilment == Product.Fulfilment.PHYSICAL
            for ln in lines
            if ln.variant.product_id in visible
        )
        fee, threshold = s.shipping_fee, s.free_shipping_threshold
        from apps.marketplace.services import zone_for

        zone = zone_for(address)  # logistics: destination-based rate when a zone matches
        if zone is not None:
            fee, threshold = zone.rate, zone.free_above
        elif needs_shipping:
            # Phase 13: a live courier rate (store setting, off by default); None keeps the
            # flat fee, so checkout never depends on the courier answering.
            from apps.orders.courier import checkout_rate

            rate = checkout_rate(
                address,
                [
                    (ln.variant, ln.quantity)
                    for ln, o in zip(lines, out_lines, strict=True)
                    if o["status"] == "ok"
                    and ln.variant.product_id in visible
                    and visible[ln.variant.product_id].fulfilment == Product.Fulfilment.PHYSICAL
                ],
                subtotal,
            )
            if rate is not None:
                fee = rate
        free = threshold is not None and subtotal >= threshold
        shipping = Decimal("0.00") if (free or not needs_shipping) else fee
    offer = _offer_for(cart, lines, visible, out_lines, subtotal, shipping)
    discounts = offer.line_discounts
    for ln in out_lines:
        ln["discount"] = discounts.get(ln["id"], Decimal("0.00"))
        ln["points_discount"] = Decimal("0.00")
    c = offer.coupon
    # Phase 14: loyalty points, after coupons, spread over the lines like a coupon discount.
    from apps.loyalty import services as loyalty

    # At least 1.00 is always left to pay, so every order has a payment to take or collect.
    payable = subtotal - offer.discount + shipping - offer.shipping_discount
    points_quote = (
        loyalty.quote(cart.customer, subtotal - offer.discount, most=payable - Decimal("1.00"))
        if subtotal > 0
        else None
    )
    points_used, points_value = 0, Decimal("0.00")
    if points_quote is not None and cart.use_points and points_quote.points > 0:
        points_used, points_value = points_quote.points, points_quote.value
        shares = _spread(
            points_value,
            {o["id"]: o["line_total"] - o["discount"] for o in out_lines if o["status"] == "ok"},
        )
        for o in out_lines:
            share = shares.get(o["id"], Decimal("0.00"))
            o["discount"] += share
            o["points_discount"] = share
    discount_total = offer.discount + points_value
    total = subtotal - discount_total + shipping - offer.shipping_discount
    deposit = deposit_for(
        [
            (visible[ln.variant.product_id], o["line_total"] - o["discount"])
            for ln, o in zip(lines, out_lines, strict=True)
            if o["status"] == "ok"
        ],
        shipping - offer.shipping_discount,
    )
    deposit_now = deposit if deposit is not None and 0 < deposit < total else None
    from apps.gift_cards import services as gift_cards

    applied = gift_cards.for_cart(cart, total)
    if deposit_now is not None:  # a deposit is paid online first; cards cannot take part
        for a in applied:
            a.amount = Decimal("0.00")
            a.problem = a.problem or "Gift cards cannot pay for items that need a deposit."
    gift_total = sum((a.amount for a in applied), Decimal("0.00"))
    return {
        "deposit_now": deposit_now,
        "gift_cards": [
            {
                "id": a.card.pk,
                "last4": a.card.last4,
                "balance": a.card.balance,
                "applied": a.amount,
                "expires_on": a.card.expires_on,
                "problem": a.problem,
            }
            for a in applied
        ],
        "gift_card_total": gift_total,
        "amount_due": total - gift_total,
        "_gift_cards": applied,  # for checkout; never serialised
        "lines": out_lines,
        "subtotal": subtotal,
        "discount_total": discount_total,
        "shipping_discount": offer.shipping_discount,
        "shipping_total": shipping - offer.shipping_discount,
        "total": total,
        "points": {
            "available": points_quote.balance,
            "usable": points_quote.points,
            "value": points_quote.value,
            "min_points": points_quote.min_points,
            "problem": points_quote.problem,
            "using": points_used > 0,
        }
        if points_quote is not None
        else None,
        "points_redeemed": points_used,
        "points_discount": points_value,
        "problems": problems,
        "item_count": sum(ln.quantity for ln in lines),
        "coupon_code": cart.coupon_code,
        "coupon": {
            "code": c.code,
            "name": c.name,
            "description": c.description,
            "automatic": not cart.coupon_code,
        }
        if c is not None and offer.benefit > 0
        else None,
        "coupon_problem": offer.problem,
        "_offer": offer,  # for checkout; never serialised
    }


def _spread(amount: Decimal, weights: dict[Any, Decimal]) -> dict[Any, Decimal]:
    """Split ``amount`` over keys in proportion to their weights, never more than a weight; the
    shares add up exactly (the rounding remainder goes to the largest weights)."""
    total = sum(weights.values(), Decimal("0"))
    if amount <= 0 or total <= 0:
        return {}
    amount = min(amount, total)
    shares = {
        k: min(w, (amount * w / total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        for k, w in weights.items()
    }
    rest = amount - sum(shares.values(), Decimal("0"))
    for k in sorted(weights, key=lambda key: weights[key], reverse=True):
        if rest == 0:
            break
        step = min(rest, weights[k] - shares[k]) if rest > 0 else max(rest, -shares[k])
        shares[k] += step
        rest -= step
    return {k: v for k, v in shares.items() if v > 0}


def set_points(cart: Cart, use: bool) -> None:
    """Phase 14: the shopper chooses to spend their loyalty points on this cart."""
    if use:
        if cart.customer is None:
            raise OrderError("sign_in_required", "Sign in to use your points.", 403)
        q = price_cart(cart)["points"]
        if q is None:
            raise OrderError("points_unavailable", "Points cannot be used in this store.", 409)
        if not q["usable"]:
            raise OrderError(
                "points_unavailable", q["problem"] or "Points cannot be used on this order.", 409
            )
    cart.use_points = bool(use)
    cart.save(update_fields=["use_points", "updated_at"])


def _offer_for(
    cart: Cart,
    lines: list[CartLine],
    visible: dict[Any, Product],
    out_lines: list[dict[str, Any]],
    subtotal: Decimal,
    shipping: Decimal,
) -> Any:
    """Phase 10: the coupon / automatic promotion for this cart (server-side only)."""
    from apps.promotions import services as promotions

    if subtotal <= 0:
        return promotions.Offer(problem="Add items to use a code." if cart.coupon_code else "")
    items = []
    keys = promotions.category_keys(list(visible.values()))
    for ln, out in zip(lines, out_lines, strict=True):
        p = visible.get(ln.variant.product_id)
        if out["status"] != "ok" or p is None:
            continue
        items.append(
            promotions.CartItem(
                ln.pk, p.pk, keys.get(p.pk, set()), p.seller_id, ln.variant.price, ln.quantity
            )
        )
    return promotions.evaluate(items, subtotal, shipping, cart.customer, cart.coupon_code)


def _first_image(v: ProductVariant) -> str | None:
    # Uses prefetched rows (see ``price_cart``): no per-line queries.
    own = list(v.media.all())
    media = (
        own[0] if own else next((m for m in v.product.media.all() if m.variant_id is None), None)
    )
    try:
        return media.asset.file.url if media else None
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Checkout
# ---------------------------------------------------------------------------
def _stock_items(
    lines: list[OrderLine] | list[tuple[ProductVariant, int]],
) -> list[tuple[ProductVariant, int]]:
    """Variants to reserve: a bundle reserves its components (scaled by quantity)."""
    need: dict[Any, int] = defaultdict(int)
    variants: dict[Any, ProductVariant] = {}
    for variant, qty in lines:  # type: ignore[misc]
        if variant.product.type == Product.Type.BUNDLE:
            for item in variant.product.bundle_items.select_related("variant__product"):
                need[item.variant_id] += item.quantity * qty
                variants[item.variant_id] = item.variant
        else:
            need[variant.pk] += qty
            variants[variant.pk] = variant
    return [(variants[k], n) for k, n in need.items()]


def _address_snapshot(customer: User | None, data: dict[str, Any]) -> dict[str, Any]:
    if data.get("address_id") and customer is not None:
        a = Address.objects.filter(pk=data["address_id"], customer=customer).first()
        if a is None:
            raise OrderError("invalid", "Address not found.", 400, {"address_id": "Not found."})
        return {
            k: getattr(a, k)
            for k in (
                "full_name",
                "phone",
                "line1",
                "line2",
                "landmark",
                "city",
                "state",
                "postal_code",
                "country",
            )
        }
    raw = data.get("address")
    if not isinstance(raw, dict):
        raise OrderError(
            "invalid", "Choose or enter a delivery address.", 400, {"address": "Required."}
        )
    try:
        clean = clean_address(raw)
    except CustomerDataError as exc:
        raise OrderError(
            "invalid", exc.detail, 400, {f"address.{k}": v for k, v in exc.fields.items()}
        ) from exc
    clean.pop("label", None)
    if customer is None and not clean.get("phone"):
        raise OrderError(
            "invalid",
            "Please fix the highlighted fields.",
            400,
            {"address.phone": "Needed so the courier can reach you."},
        )
    if data.get("save_address") and customer is not None:
        from apps.customers.services import create_address

        create_address(customer, raw)
    return clean


GUEST_ORDERS_PER_EMAIL_PER_HOUR = 5


def _guest_email(raw: Any) -> str:
    from django.core.validators import validate_email

    email = str(raw or "").strip()
    try:
        validate_email(email)
    except ValidationError as exc:
        raise OrderError(
            "invalid",
            "Please fix the highlighted fields.",
            400,
            {"email": "Enter the email address for your order updates."},
        ) from exc
    local, _, domain = email.rpartition("@")
    return f"{local}@{domain.lower()}"[:254]


# ---------------------------------------------------------------------------
# Partial payments (Phase 12): deposit now, balance later
# ---------------------------------------------------------------------------
PAID_STATUSES = (
    Payment.Status.PAID,
    Payment.Status.COLLECTED,
    Payment.Status.PARTIALLY_REFUNDED,
    Payment.Status.REFUNDED,
)


def deposit_for(lines: list[tuple[Product, Decimal]], shipping: Decimal) -> Decimal | None:
    """What is paid upfront when some physical items take a deposit: their deposit share, plus
    everything else in full, plus shipping. None when nothing takes a deposit."""
    if not any(p.deposit_percent and p.fulfilment == Product.Fulfilment.PHYSICAL for p, _ in lines):
        return None
    now = shipping
    for p, net in lines:
        pct = p.deposit_percent if p.fulfilment == Product.Fulfilment.PHYSICAL else 0
        now += (net * pct / 100).quantize(Decimal("0.01")) if pct else net
    return now


def _order_deposit(order: Order) -> Decimal | None:
    lines = [
        (ln.product, ln.net_total)
        for ln in order.lines.select_related("product")
        if ln.product is not None
    ]
    deposit = deposit_for(lines, order.shipping_total)
    return deposit if deposit is not None and 0 < deposit < order.total else None


def next_installment(order: Order) -> OrderInstallment | None:
    return (
        order.installments.filter(status=OrderInstallment.Status.DUE).order_by("created_at").first()
    )


def balance_due(order: Order) -> OrderInstallment | None:
    return order.installments.filter(
        kind=OrderInstallment.Kind.BALANCE, status=OrderInstallment.Status.DUE
    ).first()


def paid_total(order: Order) -> Decimal:
    return sum((p.amount for p in order.payments.filter(status__in=PAID_STATUSES)), Decimal("0.00"))


def _settle_installment(order: Order, payment: Payment, actor: User | None, how: str) -> None:
    """Mark the installment this payment covers as paid and update the order's payment status."""
    inst = (
        order.installments.select_for_update()
        .filter(status=OrderInstallment.Status.DUE, amount=payment.amount)
        .order_by("created_at")
        .first()
    )
    if inst is not None:
        inst.status, inst.payment, inst.paid_at = (
            OrderInstallment.Status.PAID,
            payment,
            payment.paid_at or timezone.now(),
        )
        inst.save(update_fields=["status", "payment", "paid_at", "updated_at"])
    # The status is saved before the timeline event, so the event sees the order as it now is.
    if order.installments.filter(status=OrderInstallment.Status.DUE).exists():
        order.payment_status = Order.PaymentStatus.PARTIALLY_PAID
    else:
        order.payment_status, order.paid_at = Order.PaymentStatus.PAID, payment.paid_at
    order.save(update_fields=["payment_status", "paid_at", "updated_at"])
    if inst is not None:
        label = "Deposit" if inst.kind == OrderInstallment.Kind.DEPOSIT else "Balance"
        _event(
            order,
            OrderEvent.Kind.PAYMENT,
            f"{label} of {order.currency} {inst.amount} received ({how}).",
            actor=actor,
        )


@transaction.atomic
def pay_balance_offline(actor: User, order: Order, method: Any, reference: Any) -> Order:
    """Staff record that the customer paid the balance outside the store (UPI, bank, cash)."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    inst = balance_due(order)
    if inst is None or order.payment_status != Order.PaymentStatus.PARTIALLY_PAID:
        raise OrderError("nothing_due", "No balance is due on this order.", 409)
    how = _text(method, "method", max_length=40)
    if not how:
        raise OrderError("invalid", "Say how they paid.", 400, {"method": "Required."})
    ref = _text(reference, "reference", max_length=64)
    payment = Payment.objects.create(
        order=order,
        method=Payment.Method.OFFLINE,
        status=Payment.Status.PAID,
        amount=inst.amount,
        currency=order.currency,
        provider_payment_id=ref,
        paid_at=timezone.now(),
    )
    _settle_installment(order, payment, actor, f"paid offline: {how}" + (f", {ref}" if ref else ""))
    audit.record("orders.balance_paid_offline", actor=actor, target=order)
    return order


def send_balance_reminder(actor: User, order: Order) -> None:
    """Email the customer a reminder with the link to pay their balance."""
    inst = balance_due(order)
    if inst is None or order.payment_status != Order.PaymentStatus.PARTIALLY_PAID:
        raise OrderError("nothing_due", "No balance is due on this order.", 409)
    from apps.orders.tasks import send_balance_reminder_email

    tenant_id, order_id = str(order.tenant_id), str(order.pk)
    transaction.on_commit(
        lambda: send_balance_reminder_email.delay(tenant_id=tenant_id, order_id=order_id)
    )
    _event(order, OrderEvent.Kind.NOTE, "Balance reminder emailed.", actor=actor, internal=True)
    audit.record("orders.balance_reminder_sent", actor=actor, target=order)


def checkout(
    customer: User | None,
    cart: Cart,
    data: dict[str, Any],
    *,
    staff: User | None = None,
) -> tuple[Order, dict[str, Any] | None]:
    """Place an order from the cart. Returns the order and, for online payment, checkout params.

    ``customer`` is None for guest checkout (Phase 11): the store must allow it, and the order is
    then reachable only through the secret link emailed to the guest (``order.guest_key``, set
    on the returned object for the response; only its hash is stored).
    """
    cfg = checkout_settings()
    guest_email = ""
    if customer is None and staff is not None:
        guest_email = _guest_email(data.get("email"))  # a manual order for someone new
    elif customer is None:
        if not cfg.allow_guest_checkout:
            raise OrderError("sign_in_required", "Sign in to place your order.", 403)
        guest_email = _guest_email(data.get("email"))
        recent = Order.objects.filter(
            customer__isnull=True,
            email__iexact=guest_email,
            created_at__gte=timezone.now() - timedelta(hours=1),
        ).count()
        if recent >= GUEST_ORDERS_PER_EMAIL_PER_HOUR:
            raise OrderError(
                "too_many_orders",
                "Too many orders from this email address. Please try again later or sign in.",
                429,
            )
    method = data.get("payment_method")
    allowed = (
        (Order.PaymentMethod.COD, Order.PaymentMethod.RAZORPAY, Order.PaymentMethod.OFFLINE)
        if staff is not None
        else (Order.PaymentMethod.COD, Order.PaymentMethod.RAZORPAY, Order.PaymentMethod.GIFT_CARD)
    )
    if method not in allowed:
        raise OrderError(
            "invalid", "Choose a payment method.", 400, {"payment_method": "Required."}
        )
    offline_note = ""
    if method == Order.PaymentMethod.OFFLINE:
        how = _text(data.get("offline_method"), "offline_method", max_length=40)
        ref = _text(data.get("offline_reference"), "offline_reference", max_length=64)
        if not how:
            raise OrderError(
                "invalid",
                "Say how the customer paid.",
                400,
                {"offline_method": "For example bank transfer, UPI or cash."},
            )
        offline_note = f"{how}, reference {ref}" if ref else how
    pay = payments.settings_for_tenant()
    note = _text(data.get("note"), "note", max_length=500, multiline=True)
    try:
        buyer_gstin = tax.clean_buyer_gstin(data.get("buyer_gstin"))
    except tax.TaxError as exc:
        raise OrderError(exc.code, exc.detail, exc.status, exc.fields) from exc
    with transaction.atomic():
        address = _address_snapshot(customer, data)
        priced = price_cart(cart, address)
        if not priced["lines"]:
            raise OrderError("empty_cart", "Your cart is empty.", 400)
        if priced["problems"]:
            raise OrderError(
                "cart_changed", "Some items are no longer available. Review your cart.", 409
            )
        if priced["coupon_code"] and priced["coupon_problem"]:
            # The entered code stopped applying (expired, used up...): never drop it silently.
            raise OrderError(
                "coupon_unavailable",
                f"Your code {priced['coupon_code']} no longer applies: {priced['coupon_problem']} "
                "Remove it to continue.",
                409,
            )
        total: Decimal = priced["total"]
        # Gift cards (Phase 14) pay first; the payment method covers what is left.
        due: Decimal = priced["amount_due"]
        if priced["gift_card_total"] > 0 and due <= 0:
            method = Order.PaymentMethod.GIFT_CARD
        elif method == Order.PaymentMethod.GIFT_CARD:
            raise OrderError(
                "gift_cards_short",
                "Your gift cards do not cover the whole order. Choose how to pay the rest.",
                409,
            )
        cart_products = list(
            {
                ln.variant.product_id: ln.variant.product
                for ln in cart.lines.select_related("variant__product")
            }.values()
        )
        if tax.missing_rates(cart_products):
            # A store set-up problem (no GST rate): staff see it in the admin, not the shopper.
            raise OrderError(
                "tax_setup",
                "Some items in your cart cannot be ordered right now. Please contact the store.",
                409,
            )
        if method == Order.PaymentMethod.COD and staff is None:
            if not pay.cod_enabled:
                raise OrderError("cod_unavailable", "Cash on delivery is not available.", 409)
            if customer is None and due > cfg.guest_cod_limit:
                raise OrderError(
                    "cod_guest_limit",
                    "Sign in to pay cash on delivery for this order, or pay online."
                    if cfg.guest_cod_limit <= 0
                    else f"Guests can pay cash on delivery up to {cfg.guest_cod_limit}. "
                    "Sign in or pay online.",
                    409,
                )
            if pay.cod_max_amount is not None and due > pay.cod_max_amount:
                raise OrderError(
                    "cod_limit", f"Cash on delivery is available up to {pay.cod_max_amount}.", 409
                )
        elif method == Order.PaymentMethod.RAZORPAY and not payments.online_payments_available(pay):
            raise OrderError("online_unavailable", "Online payment is not available.", 409)
        guest_key = secrets.token_urlsafe(32) if customer is None else ""
        order = Order.objects.create(
            number=inventory.next_number("ORD"),
            channel=Order.Channel.MANUAL if staff is not None else Order.Channel.ONLINE,
            created_by_id=staff.pk if staff is not None else None,
            customer=customer,
            email=customer.email if customer is not None else guest_email,
            guest_token_hash=hash_token(guest_key) if guest_key else "",
            phone=address.get("phone", ""),
            status=Order.Status.PENDING_PAYMENT,
            payment_method=method,
            payment_status=Order.PaymentStatus.UNPAID,
            currency=current_tenant().default_currency,  # type: ignore[union-attr]
            subtotal=priced["subtotal"],
            discount_total=priced["discount_total"],
            shipping_discount=priced["shipping_discount"],
            coupon_code=priced["coupon"]["code"] if priced["coupon"] else "",
            points_redeemed=priced["points_redeemed"],
            points_discount=priced["points_discount"],
            shipping_total=priced["shipping_total"],
            total=total,
            shipping_address=address,
            billing_address=address,
            customer_note=note,
        )
        order.guest_key = guest_key  # type: ignore[attr-defined]  # response only, never stored
        if staff is None and data.get("whatsapp_opt_in") is True:
            from apps.whatsapp import services as whatsapp

            if whatsapp.offered_at_checkout():  # the shopper ticked the box (never by default)
                whatsapp.set_consent(
                    order.phone, True, whatsapp.WhatsAppConsent.Source.CHECKOUT, customer
                )
        cart_lines = list(cart.lines.select_related("variant__product").order_by("created_at"))
        for i, ln in enumerate(cart_lines):
            v, p = ln.variant, ln.variant.product
            priced_line = next(x for x in priced["lines"] if x["id"] == ln.pk)
            OrderLine.objects.create(
                order=order,
                product=p,
                variant=v,
                product_name=p.name,
                variant_label=_variant_label(v),
                sku=v.sku,
                unit_price=v.price,
                quantity=ln.quantity,
                line_total=v.price * ln.quantity,
                discount_amount=priced_line["discount"],
                points_discount=priced_line["points_discount"],
                customization=priced_line["customization"],
                is_downloadable=p.is_downloadable,
                requires_shipping=p.fulfilment == Product.Fulfilment.PHYSICAL,
                position=i,
            )
        try:
            tax.apply_to_order(order, buyer_gstin)
        except tax.TaxError as exc:
            raise OrderError(exc.code, exc.detail, exc.status) from exc
        deposit = _order_deposit(order) if method != Order.PaymentMethod.OFFLINE else None
        if deposit is not None:
            if method == Order.PaymentMethod.COD:
                raise OrderError(
                    "deposit_needs_online",
                    "Some items are made for you and need a deposit paid online. "
                    "Choose to pay online.",
                    409,
                )
            OrderInstallment.objects.create(
                order=order, kind=OrderInstallment.Kind.DEPOSIT, amount=deposit
            )
            OrderInstallment.objects.create(
                order=order, kind=OrderInstallment.Kind.BALANCE, amount=order.total - deposit
            )
        offer = priced["_offer"]
        if offer.coupon is not None and offer.benefit > 0:
            from apps.promotions.services import PromotionError, redeem

            try:
                redeem(order, offer, customer)
            except PromotionError as exc:
                raise OrderError(exc.code, exc.detail, exc.status) from exc
        if order.points_redeemed:
            from apps.loyalty import services as loyalty

            try:
                if customer is None:  # a guest cart never prices points; refuse to be safe
                    raise loyalty.LoyaltyError("points_changed", "Sign in to use points.", 409)
                loyalty.redeem(order, customer, order.points_redeemed)
            except loyalty.LoyaltyError as exc:
                raise OrderError(exc.code, exc.detail, exc.status) from exc
        if priced["_gift_cards"]:
            from apps.gift_cards import services as gift_cards

            try:
                gift_cards.pay_order(order, priced["_gift_cards"])
            except gift_cards.GiftCardError as exc:
                raise OrderError(exc.code, exc.detail, exc.status) from exc
        from apps.marketplace.services import split_order

        split_order(order)  # marketplace: seller sub-orders + commission (no-op when off)
        ttl = (
            timedelta(hours=cfg.payment_link_hours)
            if staff is not None
            else timedelta(minutes=inventory.settings_for_tenant().reservation_minutes)
        )
        try:
            inventory.reserve_many(
                _stock_items([(ln.variant, ln.quantity) for ln in cart_lines]),
                order.number,
                ttl=ttl,
            )
        except inventory.InventoryError as exc:
            raise OrderError("out_of_stock", f"Not enough stock: {exc.detail}", 409) from exc
        placed = "Order created by the store." if staff is not None else "Order placed."
        _event(order, OrderEvent.Kind.STATUS, placed, actor=staff, to_status=order.status)
        if method == Order.PaymentMethod.OFFLINE:
            inventory.commit_reservation(order.number)
            now = timezone.now()
            Payment.objects.create(
                order=order,
                method=Payment.Method.OFFLINE,
                status=Payment.Status.PAID,
                amount=total,
                currency=order.currency,
                provider_payment_id=str(data.get("offline_reference") or "")[:64],
                paid_at=now,
            )
            order.payment_status, order.paid_at = Order.PaymentStatus.PAID, now
            _event(order, OrderEvent.Kind.PAYMENT, f"Paid offline ({offline_note}).", actor=staff)
            _confirm(order, "Order confirmed (paid offline).")
            cart.lines.all().delete()
            audit.record(
                "orders.order_placed",
                actor=staff,
                target=order,
                changes={"number": order.number, "channel": "manual"},
            )
            _email_order(order, guest_key)
            return order, None
        if method == Order.PaymentMethod.GIFT_CARD:
            inventory.commit_reservation(order.number)
            order.payment_status, order.paid_at = Order.PaymentStatus.PAID, timezone.now()
            _event(order, OrderEvent.Kind.PAYMENT, "Paid in full by gift card.", actor=staff)
            _confirm(order, "Order confirmed (paid by gift card).")
            _clear_cart(cart)
            audit.record(
                "orders.order_placed",
                actor=customer,
                target=order,
                changes={"number": order.number},
            )
            _email_order(order, guest_key)
            return order, None
        if method == Order.PaymentMethod.COD:
            inventory.commit_reservation(order.number)
            Payment.objects.create(
                order=order,
                method=Payment.Method.COD,
                status=Payment.Status.PENDING_COD,
                amount=due,
                currency=order.currency,
            )
            order.payment_status = Order.PaymentStatus.COD_PENDING
            _confirm(order, "Order confirmed (cash on delivery).")
            _clear_cart(cart)
            audit.record(
                "orders.order_placed",
                actor=staff or customer,
                target=order,
                changes={"number": order.number},
            )
            _email_order(order, guest_key)
            return order, None
        order.reservation_expires_at = timezone.now() + ttl
        order.save(update_fields=["reservation_expires_at", "updated_at"])
        if staff is not None:
            # Payment link: the customer pays later from their order page (existing checkout).
            audit.record(
                "orders.order_placed",
                actor=staff,
                target=order,
                changes={"number": order.number, "channel": "manual"},
            )
            _email_order(order, guest_key)
            return order, None
    # Gateway call outside the stock-locking transaction; failure cancels the order cleanly.
    try:
        params = start_online_payment(order)
    except (GatewayError, payments.PaymentError) as exc:
        cancel_order(None, order, "Payment could not be started.", release_only=True)
        raise OrderError(
            "gateway_error",
            "Online payment could not be started. Try again or use another method.",
            502,
        ) from exc
    audit.record(
        "orders.order_placed", actor=customer, target=order, changes={"number": order.number}
    )
    _email_order(order, guest_key)
    return order, params


def _clear_cart(cart: Cart) -> None:
    """The cart became an order paid without the gateway: empty it and forget its choices."""
    from apps.gift_cards.services import clear_cart

    cart.lines.all().delete()
    clear_cart(cart)
    if cart.coupon_code or cart.use_points:
        cart.coupon_code, cart.use_points = "", False
        cart.save(update_fields=["coupon_code", "use_points", "updated_at"])


def _email_order(order: Order, key: str) -> None:
    """Once the order is committed, email the order link: to a guest (private link), or to a
    signed-up customer an order the store created for them (Phase 12)."""
    from apps.orders.tasks import send_guest_order_email, send_manual_order_email

    tenant_id, order_id = str(order.tenant_id), str(order.pk)
    if key:
        transaction.on_commit(
            lambda: send_guest_order_email.delay(tenant_id=tenant_id, order_id=order_id)
        )
    elif order.channel == Order.Channel.MANUAL and order.customer_id:
        transaction.on_commit(
            lambda: send_manual_order_email.delay(tenant_id=tenant_id, order_id=order_id)
        )


def guest_order(number: str, key: str) -> Order | None:
    """The guest order with this number, only if ``key`` is its secret link key."""
    if not key or len(key) > 100:
        return None
    order = Order.objects.filter(number=number, customer__isnull=True).first()
    if order is None or not order.guest_token_hash:
        return None
    digest = hash_token(key)
    ok = hmac.compare_digest(order.guest_token_hash, digest)
    if order.guest_email_token_hash:
        ok = hmac.compare_digest(order.guest_email_token_hash, digest) or ok
    return order if ok else None


def issue_guest_email_key(order: Order) -> str:
    """A fresh secret for the emailed order link; replaces any earlier emailed one."""
    key = secrets.token_urlsafe(32)
    order.guest_email_token_hash = hash_token(key)
    order.save(update_fields=["guest_email_token_hash", "updated_at"])
    return key


def attach_guest_orders(customer: User) -> int:
    """After a customer verifies their email, their earlier guest orders join the account."""
    if customer.email_verified_at is None or not customer.email:
        return 0
    n = (
        Order.objects.filter(
            customer__isnull=True, channel=Order.Channel.ONLINE, email__iexact=customer.email
        )
        .exclude(guest_token_hash="")
        .update(customer=customer, updated_at=timezone.now())
    )
    if n:
        audit.record(
            "orders.guest_orders_attached", actor=customer, target=customer, changes={"orders": n}
        )
    return n


def start_online_payment(order: Order) -> dict[str, Any]:
    """Create (or reuse) the gateway order and return the public Checkout parameters."""
    due = next_installment(order)
    paying_balance = (
        due is not None
        and due.kind == OrderInstallment.Kind.BALANCE
        and order.payment_status == Order.PaymentStatus.PARTIALLY_PAID
        and order.status not in (Order.Status.CANCELLED, Order.Status.REFUNDED)
    )
    if order.status != Order.Status.PENDING_PAYMENT and not paying_balance:
        raise OrderError("bad_status", "This order is not awaiting payment.", 409)
    # Without installments: what is left after anything already paid (gift cards, Phase 14).
    amount = due.amount if due is not None else order.total - paid_total(order)
    pay = payments.settings_for_tenant()
    payment = order.payments.filter(
        method=Payment.Method.RAZORPAY, status=Payment.Status.CREATED, amount=amount
    ).first()
    if payment is None:
        gateway = payments.gateway_for(pay)
        g = gateway.create_order(
            amount=int(amount * 100),
            currency=order.currency,
            receipt=order.number,
            notes={"order": order.number},
        )
        payment = Payment.objects.create(
            order=order,
            method=Payment.Method.RAZORPAY,
            status=Payment.Status.CREATED,
            amount=amount,
            currency=order.currency,
            provider_order_id=g.id,
            simulated=gateway.simulated,
        )
    return {
        "key_id": payments.public_key_id(pay, payment),
        "order_id": payment.provider_order_id,
        "amount": int(payment.amount * 100),
        "currency": payment.currency,
        "simulated": payment.simulated,
        "expires_at": order.reservation_expires_at,
    }


def _confirm(order: Order, message: str) -> None:
    previous = order.status
    order.status = Order.Status.CONFIRMED
    order.reservation_expires_at = None
    if order.channel == Order.Channel.GIFT_CARD:
        pass  # delivered once the card's email has gone (gift_cards.sales.on_card_sent)
    elif not order.lines.filter(requires_shipping=True).exists():
        # Digital / service orders have nothing to ship: delivered (downloads open) on confirmation.
        order.status = Order.Status.DELIVERED
        order.delivered_at = timezone.now()
    order.save()
    tax.assign_invoice_number(order)
    _event(order, OrderEvent.Kind.STATUS, message, from_status=previous, to_status=order.status)
    from apps.marketplace.services import on_order_confirmed

    on_order_confirmed(order)
    if order.channel == Order.Channel.GIFT_CARD:
        from apps.gift_cards.sales import on_order_paid

        on_order_paid(order)


@transaction.atomic
def verify_payment(order: Order, data: dict[str, Any]) -> Order:
    """Checkout callback: verify Razorpay's signature server-side, then mark the order paid."""
    provider_order_id = str(data.get("razorpay_order_id") or "")
    payment_id = str(data.get("razorpay_payment_id") or "")
    sig = str(data.get("razorpay_signature") or "")
    payment = (
        Payment.objects.select_for_update()
        .filter(order=order, provider_order_id=provider_order_id, method=Payment.Method.RAZORPAY)
        .first()
    )
    if payment is None:
        raise OrderError("invalid_payment", "Payment does not belong to this order.", 400)
    if payment.status == Payment.Status.PAID and payment.provider_payment_id == payment_id:
        return order  # idempotent (double submit / webhook got there first)
    secret = payments.checkout_secret(payment, payments.settings_for_tenant())
    if not verify_checkout_signature(secret, provider_order_id, payment_id, sig):
        audit.record("payments.signature_rejected", target=order, changes={"order": order.number})
        raise OrderError("invalid_signature", "Payment could not be verified.", 400)
    return mark_paid(payment, payment_id, source="checkout")


@transaction.atomic
def mark_paid(payment: Payment, provider_payment_id: str, *, source: str) -> Order:
    order = Order.objects.select_for_update().get(pk=payment.order_id)
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status == Payment.Status.PAID:
        return order
    payment.status, payment.provider_payment_id, payment.paid_at = (
        Payment.Status.PAID,
        provider_payment_id,
        timezone.now(),
    )
    payment.save(update_fields=["status", "provider_payment_id", "paid_at", "updated_at"])
    from apps.payments.recon import note_paid

    note_paid(payment)
    if order.installments.exists():
        _settle_installment(order, payment, None, source)
    else:
        order.payment_status, order.paid_at = Order.PaymentStatus.PAID, payment.paid_at
        order.save(update_fields=["payment_status", "paid_at", "updated_at"])
        _event(order, OrderEvent.Kind.PAYMENT, f"Payment received ({source}).")
    if order.status in (Order.Status.PENDING_PAYMENT, Order.Status.CANCELLED):
        if not inventory.commit_reservation(order.number):
            # The hold expired before payment: try to reserve again, otherwise refund.
            try:
                items = _stock_items(
                    [
                        (ln.variant, ln.quantity)
                        for ln in order.lines.select_related("variant__product")
                        if ln.variant is not None
                    ]
                )
                inventory.reserve_many(items, order.number)
                inventory.commit_reservation(order.number)
            except inventory.InventoryError:
                _refund(
                    order,
                    payment,
                    payment.amount,
                    "Paid after the stock hold expired and stock ran out.",
                    None,
                )
                order.status, order.cancelled_at = (
                    Order.Status.CANCELLED,
                    order.cancelled_at or timezone.now(),
                )
                order.save(update_fields=["status", "cancelled_at", "updated_at"])
                _event(
                    order,
                    OrderEvent.Kind.STATUS,
                    "Cancelled and refunded: items sold out while paying.",
                    to_status=order.status,
                )
                return order
        _confirm(order, "Order confirmed (paid online).")
        if order.customer_id and order.channel == Order.Channel.ONLINE:
            # Their cart became this order. (A store-created order never touches their cart.)
            Cart.objects.filter(customer_id=order.customer_id).delete()
    audit.record(
        "orders.order_paid", target=order, changes={"number": order.number, "source": source}
    )
    return order


def handle_webhook(raw_body: bytes, signature_header: str, event_id: str) -> str:
    """Razorpay webhook: signature over the raw body, processed once per event id."""
    pay = payments.settings_for_tenant()
    secret = payments.decrypt(pay.razorpay_webhook_secret_enc)
    if not verify_webhook_signature(secret, raw_body, signature_header):
        raise OrderError("invalid_signature", "Invalid webhook signature.", 400)
    try:
        event = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise OrderError("invalid", "Invalid JSON.", 400) from exc
    kind = str(event.get("event") or "")
    event_id = (event_id or str(event.get("id") or ""))[:80]
    from apps.payments.recon import note_webhook

    note_webhook(kind)
    with transaction.atomic():
        if not event_id:
            raise OrderError("invalid", "Missing event id.", 400)
        _, created = WebhookEvent.objects.get_or_create(
            provider="razorpay", event_id=event_id, defaults={"event_type": kind[:60]}
        )
        if not created:
            return "duplicate"
        entity = ((event.get("payload") or {}).get("payment") or {}).get("entity") or {}
        if kind == "payment.captured":
            payment = Payment.objects.filter(
                provider_order_id=str(entity.get("order_id") or ""), method=Payment.Method.RAZORPAY
            ).first()
            if payment is None:
                return "unknown_order"
            if (
                int(entity.get("amount") or -1) != int(payment.amount * 100)
                or entity.get("currency") != payment.currency
            ):
                audit.record(
                    "payments.amount_mismatch", target=payment.order, changes={"event": event_id}
                )
                return "amount_mismatch"
            mark_paid(payment, str(entity.get("id") or ""), source="webhook")
            return "paid"
        if kind == "payment.failed":
            payment = Payment.objects.filter(
                provider_order_id=str(entity.get("order_id") or "")
            ).first()
            if payment and payment.status == Payment.Status.CREATED:
                payment.failure_reason = str(entity.get("error_description") or "Payment failed")[
                    :255
                ]
                payment.save(update_fields=["failure_reason", "updated_at"])
                _event(payment.order, OrderEvent.Kind.PAYMENT, "Online payment attempt failed.")
            return "failed"
        if kind == "refund.processed":
            refund = ((event.get("payload") or {}).get("refund") or {}).get("entity") or {}
            Refund.objects.filter(provider_refund_id=str(refund.get("id") or "")).update(
                status=Refund.Status.PROCESSED
            )
            return "refund"
    return "ignored"


def cancel_unpaid_orders(now: datetime | None = None) -> int:
    """Celery beat: cancel online orders whose stock hold expired unpaid (all tenants)."""
    from apps.tenancy.models import Tenant
    from core.tenant_context import rls_bypass, tenant_context

    now = now or timezone.now()
    with rls_bypass():
        due = list(
            Order.objects.filter(
                status=Order.Status.PENDING_PAYMENT, reservation_expires_at__lte=now
            ).values_list("tenant_id", "pk")
        )
        tenants = {t.pk: t for t in Tenant.objects.filter(pk__in={t for t, _ in due})}
    for tenant_id, pk in due:
        with tenant_context(tenants[tenant_id]):
            order = Order.objects.get(pk=pk)
            if order.status == Order.Status.PENDING_PAYMENT:
                cancel_order(None, order, "Payment was not completed in time.", release_only=True)
    return len(due)


# ---------------------------------------------------------------------------
# Status changes, cancellation, shipments
# ---------------------------------------------------------------------------
S = Order.Status
MANUAL_TRANSITIONS: dict[str, set[str]] = {
    S.CONFIRMED: {S.PROCESSING, S.PACKED},
    S.PROCESSING: {S.PACKED},
    S.PACKED: {S.PROCESSING},
    S.SHIPPED: {S.OUT_FOR_DELIVERY, S.DELIVERED},
    S.PARTIALLY_FULFILLED: set(),
    S.OUT_FOR_DELIVERY: {S.DELIVERED},
}
CANCELLABLE = {S.PENDING_PAYMENT, S.CONFIRMED, S.PROCESSING, S.PACKED}


@transaction.atomic
def set_status(actor: User, order: Order, to_status: str, note: str = "") -> Order:
    order = Order.objects.select_for_update().get(pk=order.pk)
    if to_status == S.CANCELLED:
        return cancel_order(actor, order, note or "Cancelled by the store.")
    if to_status not in MANUAL_TRANSITIONS.get(order.status, set()):
        raise OrderError(
            "bad_transition",
            f"An order that is {order.get_status_display().lower()} cannot become "
            f"{dict(S.choices).get(to_status, to_status).lower()}.",
            409,
        )
    if to_status == S.DELIVERED:
        return _deliver(actor, order, all_shipments=True)
    previous = order.status
    order.status = to_status
    order.save(update_fields=["status", "updated_at"])
    if to_status == S.OUT_FOR_DELIVERY:
        order.shipments.filter(status=Shipment.Status.SHIPPED).update(
            status=Shipment.Status.OUT_FOR_DELIVERY
        )
    _event(
        order,
        OrderEvent.Kind.STATUS,
        note or f"Status changed to {order.get_status_display().lower()}.",
        actor=actor,
        from_status=previous,
        to_status=to_status,
    )
    audit.record(
        "orders.status_changed",
        actor=actor,
        target=order,
        changes={"from": previous, "to": to_status},
    )
    return order


def _check_balance_before_dispatch(order: Order) -> None:
    inst = balance_due(order)
    if inst is not None and (
        order.channel == Order.Channel.EXCHANGE  # an exchange difference is always paid first
        or checkout_settings().balance_due == CheckoutSettings.BalanceDue.BEFORE_DISPATCH
    ):
        raise OrderError(
            "balance_due",
            f"The balance of {order.currency} {inst.amount} is not paid yet. Ask the customer to "
            "pay it, or record it as paid offline, before dispatching.",
            409,
        )


def _deliver(actor: User | None, order: Order, *, all_shipments: bool) -> Order:
    _check_balance_before_dispatch(order)
    previous = order.status
    now = timezone.now()
    inst = balance_due(order)
    if inst is not None:
        # Balance collected by the courier on delivery (store setting "on delivery").
        payment = Payment.objects.create(
            order=order,
            method=Payment.Method.COD,
            status=Payment.Status.COLLECTED,
            amount=inst.amount,
            currency=order.currency,
            paid_at=now,
        )
        _settle_installment(order, payment, actor, "collected on delivery")
    if all_shipments:
        from apps.marketplace.services import on_shipment_delivered

        for shipment in order.shipments.exclude(status=Shipment.Status.DELIVERED):
            shipment.status, shipment.delivered_at = Shipment.Status.DELIVERED, now
            shipment.save(update_fields=["status", "delivered_at", "updated_at"])
            on_shipment_delivered(shipment)
    order.status, order.delivered_at = S.DELIVERED, now
    if (
        order.payment_method == Order.PaymentMethod.COD
        and order.payment_status == Order.PaymentStatus.COD_PENDING
    ):
        order.payment_status, order.paid_at = Order.PaymentStatus.PAID, now
        Payment.objects.filter(order=order, status=Payment.Status.PENDING_COD).update(
            status=Payment.Status.COLLECTED, paid_at=now
        )
        _event(order, OrderEvent.Kind.PAYMENT, "Cash collected on delivery.", actor=actor)
    order.save()
    _event(
        order,
        OrderEvent.Kind.STATUS,
        "Delivered.",
        actor=actor,
        from_status=previous,
        to_status=S.DELIVERED,
    )
    audit.record(
        "orders.status_changed",
        actor=actor,
        target=order,
        changes={"from": previous, "to": S.DELIVERED},
    )
    return order


@transaction.atomic
def cancel_order(
    actor: User | None,
    order: Order,
    reason: str,
    *,
    by_customer: bool = False,
    release_only: bool = False,
) -> Order:
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.status not in CANCELLABLE:
        raise OrderError(
            "not_cancellable", "Shipped orders cannot be cancelled. Request a return instead.", 409
        )
    if by_customer and order.status not in (S.PENDING_PAYMENT, S.CONFIRMED):
        raise OrderError(
            "not_cancellable", "This order is already being prepared. Contact the store.", 409
        )
    if by_customer and order.channel == Order.Channel.EXCHANGE:
        raise OrderError("not_cancellable", "To change an exchange, contact the store.", 409)
    previous = order.status
    inventory.release_reservation(order.number)  # unpaid holds
    from apps.marketplace.services import on_order_cancelled
    from apps.promotions.services import release

    release(order)  # the coupon use goes back to the customer

    on_order_cancelled(order)
    if order.channel == Order.Channel.GIFT_CARD:
        from apps.gift_cards.sales import on_order_cancelled as cancel_gift_card

        cancel_gift_card(order, actor)
    if not release_only:
        for ln in order.lines.select_related("variant__product"):
            open_qty = ln.quantity - ln.cancelled_quantity  # cancelled units went back already
            if ln.variant is not None and open_qty > 0:
                for variant, qty in _stock_items([(ln.variant, open_qty)]):
                    inventory.restock(
                        order.number, variant.pk, qty, actor=actor, reason="cancelled"
                    )
    if refundable(order) > 0:
        refund_paid(order, refundable(order), "Order cancelled.", actor)
        order.refresh_from_db()
    order.installments.filter(status=OrderInstallment.Status.DUE).update(
        status=OrderInstallment.Status.CANCELLED
    )
    order.payments.filter(status__in=[Payment.Status.CREATED, Payment.Status.PENDING_COD]).update(
        status=Payment.Status.CANCELLED
    )
    if order.payment_status in (Order.PaymentStatus.UNPAID, Order.PaymentStatus.COD_PENDING):
        order.payment_status = Order.PaymentStatus.VOID
    order.status, order.cancelled_at, order.reservation_expires_at = (
        S.CANCELLED,
        timezone.now(),
        None,
    )
    order.save()
    if order.channel == Order.Channel.EXCHANGE:
        from apps.orders.exchanges import on_replacement_cancelled

        on_replacement_cancelled(actor, order)
    who = "customer" if by_customer else ("store" if actor else "system")
    _event(
        order,
        OrderEvent.Kind.STATUS,
        f"Cancelled by the {who}: {reason}"[:500],
        actor=actor,
        from_status=previous,
        to_status=S.CANCELLED,
    )
    audit.record("orders.order_cancelled", actor=actor, target=order, changes={"by": who})
    return order


def cancel_seller_lines(actor: User | None, order: Order, seller_id: Any, who: str) -> Decimal:
    """Cancel one marketplace seller's unshipped units and settle the money (Phase 12).

    The stock goes back, the units are marked cancelled (never shipped, returned or paid out),
    and their value (net of discounts, tax included: prices are tax-inclusive) is refunded to
    the original payment, or taken off what is still to be collected on delivery. Shipping is
    kept: the rest of the order still ships. Returns the amount. Runs inside the caller's
    transaction.
    """
    order = Order.objects.select_for_update().get(pk=order.pk)
    amount = Decimal("0.00")
    for ln in (
        order.lines.select_for_update(of=("self",))
        .select_related("variant__product")
        .filter(seller_id=seller_id)
    ):
        qty = ln.to_ship if ln.requires_shipping else ln.quantity - ln.cancelled_quantity
        if qty <= 0:
            continue
        share = (ln.net_total * qty / ln.quantity).quantize(Decimal("0.01"))
        amount += share
        if ln.variant is not None:
            for variant, units in _stock_items([(ln.variant, qty)]):
                inventory.restock(order.number, variant.pk, units, actor=actor, reason="cancelled")
        ln.cancelled_quantity += qty
        ln.save(update_fields=["cancelled_quantity", "updated_at"])
    if amount <= 0:
        return amount
    amount = min(amount, order.amount_due)
    order.cancelled_total += amount
    order.save(update_fields=["cancelled_total", "updated_at"])
    cod = order.payments.filter(status=Payment.Status.PENDING_COD).first()
    inst = balance_due(order)
    if inst is not None:
        # A deposit order: take the cancelled value off the balance first, then refund.
        off_balance = min(amount, inst.amount)
        if off_balance >= inst.amount:
            inst.status = OrderInstallment.Status.CANCELLED
            order.payment_status, order.paid_at = Order.PaymentStatus.PAID, timezone.now()
            order.save(update_fields=["payment_status", "paid_at", "updated_at"])
        else:
            inst.amount -= off_balance
        inst.save(update_fields=["status", "amount", "updated_at"])
        rest = amount - off_balance
        if rest > 0:
            refund_paid(order, rest, f"Items cancelled: {who} could not fulfil them.", actor)
        how = "taken off your balance" + (" and the rest refunded" if rest > 0 else "")
    elif refundable(order) > 0:
        refund_paid(order, amount, f"Items cancelled: {who} could not fulfil them.", actor)
        how = "refunded to your original payment"
    elif cod is not None:
        cod.amount = max(Decimal("0.00"), cod.amount - amount)
        cod.save(update_fields=["amount", "updated_at"])
        how = f"taken off the amount to pay on delivery (now {order.currency} {cod.amount})"
    else:
        how = "not charged"
    _event(
        order,
        OrderEvent.Kind.STATUS,
        f"Items from {who} were cancelled: {order.currency} {amount} {how}.",
        actor=actor,
    )
    audit.record(
        "orders.seller_lines_cancelled",
        actor=actor,
        target=order,
        changes={"seller": str(seller_id), "amount": str(amount)},
    )
    left = order.lines.filter(
        requires_shipping=True, shipped_quantity__lt=F("quantity") - F("cancelled_quantity")
    ).exists()
    if order.status == S.PARTIALLY_FULFILLED and not left:
        # The other sellers already shipped everything that is left.
        if order.shipments.exclude(status=Shipment.Status.DELIVERED).exists():
            order.status = S.SHIPPED
            order.save(update_fields=["status", "updated_at"])
            _event(
                order,
                OrderEvent.Kind.STATUS,
                "Everything left in the order has shipped.",
                actor=actor,
                from_status=S.PARTIALLY_FULFILLED,
                to_status=S.SHIPPED,
            )
        else:
            _deliver(actor, order, all_shipments=False)
    return amount


SHIPPABLE = (S.CONFIRMED, S.PROCESSING, S.PACKED, S.PARTIALLY_FULFILLED)


def check_shippable(order: Order) -> None:
    if order.status not in SHIPPABLE:
        raise OrderError("bad_status", "This order cannot be shipped now.", 409)
    _check_balance_before_dispatch(order)


def shipment_lines(order: Order, raw: Any) -> tuple[dict[str, OrderLine], dict[str, int]]:
    """The order's shippable lines (locked) and what to ship: ``raw`` is {line id: quantity},
    empty for everything left."""
    lines = {
        str(ln.pk): ln for ln in order.lines.select_for_update().filter(requires_shipping=True)
    }
    todo: dict[str, int] = (
        {k: ln.to_ship for k, ln in lines.items() if ln.to_ship > 0}
        if not raw
        else raw
        if isinstance(raw, dict)
        else {}
    )
    errors: dict[str, str] = {}
    for k, q in todo.items():
        ln = lines.get(str(k))
        if ln is None:
            errors[f"lines.{k}"] = "Not a shippable line of this order."
        elif not isinstance(q, int) or not 0 <= q <= ln.to_ship:
            errors[f"lines.{k}"] = f"Between 0 and {ln.to_ship}."
    todo = {str(k): q for k, q in todo.items() if isinstance(q, int) and q > 0}
    if not errors and not todo:
        errors["lines"] = "Nothing left to ship."
    if errors:
        raise OrderError("invalid", "Please fix the shipment.", 400, errors)
    return lines, todo


def next_shipment_number(order: Order) -> str:
    return f"{order.number}-S{order.shipments.count() + 1}"


def record_shipment(
    actor: User | None,
    order: Order,
    lines: dict[str, OrderLine],
    todo: dict[str, int],
    fields: dict[str, Any],
    message: str,
) -> Shipment:
    """Create the shipment for ``todo`` and move the order on. ``message`` may use {number}."""
    shipment = Shipment.objects.create(
        order=order,
        number=next_shipment_number(order),
        created_by_id=actor.pk if actor else None,
        **fields,
    )
    for k, q in todo.items():
        ln = lines[k]
        ShipmentLine.objects.create(shipment=shipment, order_line=ln, quantity=q)
        ln.shipped_quantity += q
        ln.save(update_fields=["shipped_quantity", "updated_at"])
    complete = all(ln.to_ship == 0 for ln in lines.values())
    previous = order.status
    order.status = S.SHIPPED if complete else S.PARTIALLY_FULFILLED
    order.save(update_fields=["status", "updated_at"])
    _event(
        order,
        OrderEvent.Kind.SHIPMENT,
        message.replace("{number}", shipment.number),
        actor=actor,
        from_status=previous,
        to_status=order.status,
    )
    audit.record(
        "orders.shipment_created", actor=actor, target=order, changes={"shipment": shipment.number}
    )
    from apps.webhooks.events import on_shipment

    on_shipment(order, shipment)
    return shipment


@transaction.atomic
def create_shipment(actor: User, order: Order, data: dict[str, Any]) -> Shipment:
    order = Order.objects.select_for_update().get(pk=order.pk)
    check_shippable(order)
    lines, todo = shipment_lines(order, data.get("lines"))
    carrier = _text(data.get("carrier"), "carrier", max_length=80)
    tracking = _text(data.get("tracking_number"), "tracking_number", max_length=80)
    url = (data.get("tracking_url") or "").strip()
    if url and not (url.startswith("https://") and len(url) <= 300):
        raise OrderError(
            "invalid",
            "Tracking links must start with https://.",
            400,
            {"tracking_url": "https only."},
        )
    tracking_text = f" via {carrier}" if carrier else ""
    tracking_text += f", tracking {tracking}" if tracking else ""
    return record_shipment(
        actor,
        order,
        lines,
        todo,
        {"carrier": carrier, "tracking_number": tracking, "tracking_url": url},
        f"Shipment {{number}} sent{tracking_text}.",
    )


@transaction.atomic
def update_shipment(actor: User | None, shipment: Shipment, status: str) -> Shipment:
    if status not in (Shipment.Status.OUT_FOR_DELIVERY, Shipment.Status.DELIVERED):
        raise OrderError("invalid", "Choose out for delivery or delivered.", 400)
    order = Order.objects.select_for_update().get(pk=shipment.order_id)
    shipment.status = status
    if status == Shipment.Status.DELIVERED:
        shipment.delivered_at = timezone.now()
    shipment.save()
    if status == Shipment.Status.DELIVERED:
        from apps.marketplace.services import on_shipment_delivered

        on_shipment_delivered(shipment)
    _event(
        order,
        OrderEvent.Kind.SHIPMENT,
        f"Shipment {shipment.number}: {shipment.get_status_display().lower()}.",
        actor=actor,
    )
    fully_shipped = not order.lines.filter(
        requires_shipping=True, shipped_quantity__lt=F("quantity") - F("cancelled_quantity")
    ).exists()
    if (
        status == Shipment.Status.DELIVERED
        and fully_shipped
        and not order.shipments.exclude(status=Shipment.Status.DELIVERED).exists()
    ):
        _deliver(actor, order, all_shipments=False)
    elif status == Shipment.Status.OUT_FOR_DELIVERY and order.status == S.SHIPPED:
        order.status = S.OUT_FOR_DELIVERY
        order.save(update_fields=["status", "updated_at"])
        _event(
            order,
            OrderEvent.Kind.STATUS,
            "Out for delivery.",
            actor=actor,
            from_status=S.SHIPPED,
            to_status=S.OUT_FOR_DELIVERY,
        )
    return shipment


@transaction.atomic
def add_note(actor: User, order: Order, message: str, internal: bool) -> None:
    text = _text(message, "message", max_length=500, multiline=True)
    if not text:
        raise OrderError("invalid", "Write a note.", 400, {"message": "Required."})
    _event(order, OrderEvent.Kind.NOTE, text, actor=actor, internal=internal)


def bulk_status(actor: User, orders: list[Order], to_status: str) -> dict[str, Any]:
    done, skipped = [], []
    for order in orders:
        try:
            set_status(actor, order, to_status)
            done.append(order.number)
        except OrderError as exc:
            skipped.append({"number": order.number, "reason": exc.detail})
    return {"updated": done, "skipped": skipped}


# ---------------------------------------------------------------------------
# Refunds and returns
# ---------------------------------------------------------------------------
def _refund(
    order: Order, payment: Payment, amount: Decimal, reason: str, actor: User | None
) -> Refund:
    amount = min(amount, payment.amount - payment.refunded_amount)
    if amount <= 0:
        raise OrderError("nothing_to_refund", "Nothing left to refund.", 409)
    manual = (
        payment.method != Payment.Method.RAZORPAY
    )  # COD and in-store tenders: paid back by hand
    credit = payment.method == Payment.Method.CREDIT  # exchange credit: goes back to its order
    gift = payment.method == Payment.Method.GIFT_CARD  # goes back onto the card (Phase 14)
    provider_id = ""
    if not manual:
        try:
            gateway = (
                payments.gateway_for(payments.settings_for_tenant())
                if not payment.simulated
                else None
            )
            if gateway is None:
                from apps.payments.gateway import SimulatedGateway

                gateway = SimulatedGateway()
            provider_id = gateway.refund(
                payment_id=payment.provider_payment_id,
                amount=int(amount * 100),
                notes={"order": order.number},
            )
        except GatewayError as exc:
            raise OrderError(
                "refund_failed", f"The refund could not be processed: {exc}", 502
            ) from exc
    refund = Refund.objects.create(
        payment=payment,
        amount=amount,
        provider_refund_id=provider_id,
        status=Refund.Status.PROCESSED if (manual or payment.simulated) else Refund.Status.PENDING,
        reason=reason[:255],
        manual=manual and not credit and not gift,
        created_by_id=actor.pk if actor else None,
    )
    payment.refunded_amount += amount
    payment.status = (
        Payment.Status.REFUNDED
        if payment.refunded_amount >= payment.amount
        else Payment.Status.PARTIALLY_REFUNDED
    )
    payment.save(update_fields=["refunded_amount", "status", "updated_at"])
    order.refunded_total += amount
    order.payment_status = (
        Order.PaymentStatus.REFUNDED
        if order.refunded_total >= paid_total(order)
        else Order.PaymentStatus.PARTIALLY_REFUNDED
    )
    order.save(update_fields=["refunded_total", "payment_status", "updated_at"])
    if credit:
        _return_credit(order, amount, reason, actor)
    elif gift:
        from apps.gift_cards.services import refund_payment

        refund_payment(payment, amount, reason, actor)
        _event(
            order,
            OrderEvent.Kind.PAYMENT,
            f"Refund of {order.currency} {amount} put back on gift card ending "
            f"{payment.provider_payment_id}.",
            actor=actor,
            push="returns",
        )
    else:
        how = (
            "recorded (paid back outside the gateway)"
            if manual
            else "sent to the original payment method"
        )
        _event(
            order,
            OrderEvent.Kind.PAYMENT,
            f"Refund of {order.currency} {amount} {how}.",
            actor=actor,
            push="returns",
        )
    audit.record("orders.refund", actor=actor, target=order, changes={"amount": str(amount)})
    from apps.loyalty.services import on_refund as loyalty_refund
    from apps.webhooks.events import on_refund
    from apps.whatsapp.services import on_refund as whatsapp_refund

    on_refund(order, refund)
    whatsapp_refund(order, refund)
    loyalty_refund(order)
    from apps.referrals.services import on_order_changed as referral_order_changed

    referral_order_changed(order)
    return refund


def _return_credit(repl: Order, amount: Decimal, reason: str, actor: User | None) -> None:
    """Exchange credit given back by a replacement order. Before the returned items arrive the
    exchange is simply off (the customer kept them): the credit goes back to the original order
    with nothing refunded. Once they are back, the credit is refunded to the original payment."""
    original = repl.exchange_for
    rr = ReturnRequest.objects.filter(replacement_order=repl).first()
    if (
        original is None
        or rr is None
        or rr.status
        in (
            ReturnRequest.Status.REQUESTED,
            ReturnRequest.Status.APPROVED,
            ReturnRequest.Status.CANCELLED,
        )
    ):
        _event(
            repl,
            OrderEvent.Kind.PAYMENT,
            f"Exchange credit of {repl.currency} {amount} given back to order "
            f"{original.number if original else ''}.",
            actor=actor,
        )
        return
    _event(
        repl,
        OrderEvent.Kind.PAYMENT,
        f"Refund of {repl.currency} {amount} (exchange credit) sent to the payment of order "
        f"{original.number}.",
        actor=actor,
        push="returns",
    )
    refund_paid(original, amount, f"{reason} (replacement {repl.number})", actor)


def refundable(order: Order) -> Decimal:
    """What can still be refunded: everything paid, less what was already refunded, less what
    is in use as exchange credit on a replacement order (Phase 12)."""
    in_use = sum(
        (
            p.amount - p.refunded_amount
            for p in Payment.objects.filter(
                order__exchange_for=order, method=Payment.Method.CREDIT, status__in=PAID_STATUSES
            )
        ),
        Decimal("0.00"),
    )
    return max(Decimal("0.00"), paid_total(order) - order.refunded_total - in_use)


def refund_paid(order: Order, amount: Decimal, reason: str, actor: User | None) -> Decimal:
    """Refund ``amount`` across the order's payments, newest first (a deposit order has two).
    Never more than was paid. Returns the amount refunded."""
    left = min(amount, refundable(order))
    done = Decimal("0.00")
    for payment in order.payments.filter(
        status__in=[
            Payment.Status.PAID,
            Payment.Status.COLLECTED,
            Payment.Status.PARTIALLY_REFUNDED,
        ]
    ).order_by("-paid_at", "-created_at"):
        if left <= 0:
            break
        take = min(left, payment.amount - payment.refunded_amount)
        if take <= 0:
            continue
        _refund(order, payment, take, reason, actor)
        order.refresh_from_db()
        left -= take
        done += take
    return done


@transaction.atomic
def manual_refund(actor: User, order: Order, amount: Any, reason: str) -> Order:
    """Goodwill / partial refund outside a return (staff with orders.order.refund)."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    try:
        value = Decimal(str(amount)).quantize(Decimal("0.01"))
    except ArithmeticError as exc:
        raise OrderError("invalid", "Use an amount.", 400, {"amount": "Invalid."}) from exc
    most = refundable(order)
    from apps.gift_cards import sales as gift_card_sales

    card_left = gift_card_sales.refundable_value(order)
    if card_left is not None:  # a gift card sale: never more than the card's unused value
        most = min(most, card_left)
        if most <= 0 < refundable(order):
            raise OrderError(
                "card_used", "The gift card has been used, so there is nothing to refund.", 409
            )
    if most <= 0:
        raise OrderError("not_paid", "This order has no payment to refund.", 409)
    if not value.is_finite() or value <= 0 or value > most:
        raise OrderError(
            "invalid", f"Refund between 0.01 and {most}.", 400, {"amount": "Out of range."}
        )
    refund_paid(order, value, _text(reason, "reason", max_length=200) or "Refund", actor)
    if card_left is not None:
        gift_card_sales.on_sale_refunded(order, value, actor)
    order.refresh_from_db()
    return order


def _returnable(order: Order) -> dict[str, int]:
    pending = defaultdict(int)
    for rl in ReturnLine.objects.filter(
        return_request__order=order,
        return_request__status__in=[ReturnRequest.Status.REQUESTED, ReturnRequest.Status.APPROVED],
    ):
        pending[str(rl.order_line_id)] += rl.quantity
    return {
        str(ln.pk): ln.quantity - ln.cancelled_quantity - ln.returned_quantity - pending[str(ln.pk)]
        for ln in order.lines.filter(requires_shipping=True)
    }


@transaction.atomic
def request_return(customer: User, order: Order, data: dict[str, Any]) -> ReturnRequest:
    order = Order.objects.select_for_update().get(pk=order.pk)
    s = checkout_settings()
    if order.status != S.DELIVERED or order.delivered_at is None:
        raise OrderError("not_returnable", "Returns are possible once the order is delivered.", 409)
    if timezone.now() > order.delivered_at + timedelta(days=s.return_window_days):
        raise OrderError(
            "window_closed",
            f"Returns are accepted within {s.return_window_days} days of delivery.",
            409,
        )
    reason = data.get("reason")
    if reason not in RETURN_REASONS:
        raise OrderError("invalid", "Choose a reason.", 400, {"reason": "Required."})
    allowed = _returnable(order)
    raw = data.get("lines") if isinstance(data.get("lines"), dict) else {}
    lines = {k: q for k, q in raw.items() if isinstance(q, int) and q > 0}
    errors = {
        f"lines.{k}": f"At most {allowed.get(str(k), 0)}."
        for k, q in lines.items()
        if q > allowed.get(str(k), 0)
    }
    if not lines:
        errors["lines"] = "Choose what to return."
    if errors:
        raise OrderError("invalid", "Please fix the return.", 400, errors)
    resolution = data.get("resolution") or ReturnRequest.Resolution.REFUND
    if resolution not in ReturnRequest.Resolution.values:
        raise OrderError("invalid", "Choose a refund or an exchange.", 400, {"resolution": "?"})
    items: list[dict[str, Any]] = []
    if resolution == ReturnRequest.Resolution.EXCHANGE:
        if not s.allow_exchanges:
            raise OrderError("exchanges_off", "This store does not offer exchanges.", 409)
        from apps.orders.exchanges import clean_items

        items = clean_items(order, data.get("exchange_items"))
    rr = ReturnRequest.objects.create(
        order=order,
        number=f"{order.number}-R{order.returns.count() + 1}",
        reason=reason,
        resolution=resolution,
        exchange_items=items,
        customer_note=_text(data.get("note"), "note", max_length=500, multiline=True),
    )
    for k, q in lines.items():
        ReturnLine.objects.create(return_request=rr, order_line_id=k, quantity=q)
    _event(
        order,
        OrderEvent.Kind.RETURN,
        f"{'Exchange' if items else 'Return'} {rr.number} requested: {RETURN_REASONS[reason]}.",
    )
    audit.record(
        "orders.return_requested", actor=customer, target=order, changes={"return": rr.number}
    )
    return rr


@transaction.atomic
def decide_return(
    actor: User,
    rr: ReturnRequest,
    approve: bool,
    note: str = "",
    *,
    resolution: str | None = None,
    exchange_items: Any = None,
) -> ReturnRequest:
    """Approve or reject. On approval staff may settle it as a refund or an exchange (and change
    the replacement items); an exchange reserves and creates the replacement first."""
    rr = ReturnRequest.objects.select_for_update().get(pk=rr.pk)
    if rr.status != ReturnRequest.Status.REQUESTED:
        raise OrderError("bad_status", "This return has already been decided.", 409)
    rr.staff_note = _text(note, "note", max_length=500, multiline=True)
    if approve:
        if resolution is not None:
            if resolution not in ReturnRequest.Resolution.values:
                raise OrderError(
                    "invalid", "Choose a refund or an exchange.", 400, {"resolution": "?"}
                )
            rr.resolution = resolution
        if rr.resolution == ReturnRequest.Resolution.EXCHANGE:
            from apps.orders.exchanges import clean_items, create_replacement

            order = Order.objects.select_for_update().get(pk=rr.order_id)
            if exchange_items is not None:
                rr.exchange_items = clean_items(order, exchange_items)
            create_replacement(actor, rr, order)
        else:
            rr.exchange_items = []
    rr.status = ReturnRequest.Status.APPROVED if approve else ReturnRequest.Status.REJECTED
    rr.save()
    verdict = "approved" if approve else "rejected"
    _event(
        rr.order,
        OrderEvent.Kind.RETURN,
        f"Return {rr.number} {verdict}.{(' ' + rr.staff_note) if rr.staff_note else ''}",
        actor=actor,
        push="returns",
    )
    audit.record(
        f"orders.return_{verdict}", actor=actor, target=rr.order, changes={"return": rr.number}
    )
    return rr


@transaction.atomic
def receive_return(actor: User, rr: ReturnRequest, restock: bool = True) -> ReturnRequest:
    rr = ReturnRequest.objects.select_for_update().get(pk=rr.pk)
    if rr.status != ReturnRequest.Status.APPROVED:
        raise OrderError("bad_status", "Approve the return before receiving it.", 409)
    order = Order.objects.select_for_update().get(pk=rr.order_id)
    for rl in rr.lines.select_related("order_line__variant__product"):
        ln = rl.order_line
        if restock and ln.variant is not None:
            for variant, qty in _stock_items([(ln.variant, rl.quantity)]):
                inventory.restock(
                    order.number, variant.pk, qty, actor=actor, reason="customer_return"
                )
        ln.returned_quantity += rl.quantity
        ln.save(update_fields=["returned_quantity", "updated_at"])
    rr.status = ReturnRequest.Status.RECEIVED
    rr.save(update_fields=["status", "updated_at"])
    from apps.marketplace.services import on_return_received

    on_return_received(rr)
    if rr.resolution == ReturnRequest.Resolution.EXCHANGE:
        from apps.orders.exchanges import settle_on_receipt

        settle_on_receipt(actor, rr, order)
        rr.save(update_fields=["status", "refund_amount", "updated_at"])
    if not order.lines.filter(
        requires_shipping=True, returned_quantity__lt=F("quantity") - F("cancelled_quantity")
    ).exists():
        previous = order.status
        order.status = S.RETURNED
        order.save(update_fields=["status", "updated_at"])
        _event(
            order,
            OrderEvent.Kind.STATUS,
            "All items returned.",
            actor=actor,
            from_status=previous,
            to_status=S.RETURNED,
        )
    _event(
        order,
        OrderEvent.Kind.RETURN,
        f"Return {rr.number} received{' and restocked' if restock else ''}.",
        actor=actor,
    )
    return rr


@transaction.atomic
def refund_return(actor: User, rr: ReturnRequest, amount: Any = None) -> ReturnRequest:
    rr = ReturnRequest.objects.select_for_update().get(pk=rr.pk)
    if rr.status != ReturnRequest.Status.RECEIVED:
        raise OrderError("bad_status", "Receive the returned items before refunding.", 409)
    order = Order.objects.select_for_update().get(pk=rr.order_id)
    # What the customer actually paid for the returned units (after their share of any discount).
    default = sum(
        (
            (rl.order_line.net_total * rl.quantity / rl.order_line.quantity).quantize(
                Decimal("0.01")
            )
            for rl in rr.lines.select_related("order_line")
        ),
        Decimal("0.00"),
    )
    try:
        value = Decimal(str(amount)) if amount not in (None, "") else default
    except ArithmeticError as exc:
        raise OrderError("invalid", "Use an amount.", 400, {"amount": "Invalid."}) from exc
    most = refundable(order)
    if most <= 0:
        raise OrderError("not_paid", "This order has no payment to refund.", 409)
    if not value.is_finite() or value <= 0 or value > most:
        raise OrderError(
            "invalid", f"Refund between 0.01 and {most}.", 400, {"amount": "Out of range."}
        )
    refund_paid(order, value.quantize(Decimal("0.01")), f"Return {rr.number}", actor)
    rr.status, rr.refund_amount = ReturnRequest.Status.REFUNDED, value
    rr.save(update_fields=["status", "refund_amount", "updated_at"])
    order.refresh_from_db()
    if order.status == S.RETURNED:
        order.status = S.REFUNDED
        order.save(update_fields=["status", "updated_at"])
        _event(
            order,
            OrderEvent.Kind.STATUS,
            "Refunded.",
            actor=actor,
            from_status=S.RETURNED,
            to_status=S.REFUNDED,
        )
    return rr


# ---------------------------------------------------------------------------
# Downloads and reviews
# ---------------------------------------------------------------------------
def download_for(customer: User | None, order: Order, file_id: Any) -> ProductFile:
    """``customer`` is None for a guest order already opened with its secret key."""
    if customer is not None and order.customer_id != customer.pk:
        raise OrderError("not_found", "Not found.", 404)
    if order.payment_status not in (Order.PaymentStatus.PAID,) or order.status == S.CANCELLED:
        raise OrderError("not_paid", "Downloads open once the order is paid.", 403)
    products = order.lines.filter(is_downloadable=True).values_list("product_id", flat=True)
    f = ProductFile.objects.filter(pk=file_id, product_id__in=list(products)).first()
    if f is None:
        raise OrderError("not_found", "File not found.", 404)
    return f


def can_review(customer: User, product: Product) -> bool:
    return OrderLine.objects.filter(
        order__customer=customer, product=product, order__delivered_at__isnull=False
    ).exists()


@transaction.atomic
def submit_review(customer: User, product: Product, data: dict[str, Any]) -> Review:
    if not can_review(customer, product):
        raise OrderError("not_eligible", "You can review products from your delivered orders.", 403)
    rating = data.get("rating")
    if not isinstance(rating, int) or not 1 <= rating <= 5:
        raise OrderError("invalid", "Choose 1 to 5 stars.", 400, {"rating": "1 to 5."})
    title = _text(data.get("title"), "title", max_length=120)
    body = _text(data.get("body"), "body", max_length=3000, multiline=True)
    if Review.objects.filter(product=product, customer=customer).exists():
        raise OrderError("already_reviewed", "You have already reviewed this product.", 409)
    name = (customer.first_name or "").strip() or "Customer"
    review = Review.objects.create(
        product=product,
        customer=customer,
        rating=rating,
        title=title,
        body=body,
        author_name=f"{name} {customer.last_name[:1]}.".strip() if customer.last_name else name,
    )
    audit.record(
        "orders.review_submitted", actor=customer, target=product, changes={"rating": rating}
    )
    return review


def review_summary(product: Product) -> dict[str, Any]:
    qs = Review.objects.filter(product=product, status=Review.Status.PUBLISHED)
    agg = qs.aggregate(total=Sum("rating"))
    count = qs.count()
    return {"count": count, "average": round(agg["total"] / count, 1) if count else None}


def customer_orders(customer: User):  # type: ignore[no-untyped-def]
    return Order.objects.filter(customer=customer).filter(
        ~Q(status=S.PENDING_PAYMENT) | Q(reservation_expires_at__gt=timezone.now())
    )
