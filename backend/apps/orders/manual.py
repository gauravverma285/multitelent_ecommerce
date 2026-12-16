"""Manual orders (Phase 12): staff create an order for a customer (phone or email orders).

Everything goes through the shopper's checkout: the same pricing, coupons, GST, shipping
zones, marketplace split and stock reservations. Only the payment choices differ:

* ``cod``: cash on delivery, confirmed at once;
* ``razorpay``: a payment link. The order waits for payment with the stock held for
  ``CheckoutSettings.payment_link_hours``; the customer pays from their order page with the
  existing Razorpay checkout (signed-up customers in their account, others by private link);
* ``offline``: already paid (bank transfer, UPI to the shop, cash at the counter...), recorded
  by staff with a reference.

The order belongs to the customer account with that email, if there is one in this store;
otherwise it is a guest order reached by the private link emailed to that address.
"""

from __future__ import annotations

import secrets
from typing import Any

from django.db import transaction

from apps.accounts.models import PrincipalType, User
from apps.orders import services
from apps.orders.models import Cart, Order

MAX_LINES = 50


def _customer_for(email: str) -> User | None:
    return User.objects.filter(
        principal_type=PrincipalType.CUSTOMER, email__iexact=email, status=User.Status.ACTIVE
    ).first()


def _build_cart(data: dict[str, Any]) -> Cart:
    """A cart that only exists inside this request: no customer, and a token nobody is ever
    given (only its hash is stored), so no shopper can reach it. It is deleted after use."""
    raw = data.get("lines")
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_LINES:
        raise services.OrderError(
            "invalid", "Add at least one item.", 400, {"lines": f"Add 1 to {MAX_LINES} items."}
        )
    cart = Cart.objects.create(token_hash=services.hash_token(secrets.token_urlsafe(32)))
    for i, r in enumerate(raw):
        r = r if isinstance(r, dict) else {}
        try:
            services.add_to_cart(cart, r.get("variant"), r.get("quantity"), r.get("customization"))
        except services.OrderError as exc:
            fields = {f"lines[{i}].{k}": v for k, v in (exc.fields or {}).items()}
            raise services.OrderError(
                exc.code, exc.detail, exc.status, fields or {f"lines[{i}]": exc.detail}
            ) from exc
    code = str(data.get("coupon_code") or "").strip()
    if code:
        services.set_coupon(cart, code)
    return cart


def search_items(q: str) -> list[dict[str, Any]]:
    """Variants staff can add to a manual order: the products the online store sells, with the
    stock available to sell online (always shown to staff, whatever the storefront shows)."""
    from django.db.models import Q

    from apps.catalog.api import visible_categories, visible_products
    from apps.catalog.models import ProductVariant

    q = (q or "").strip()[:64]
    if not q:
        return []
    products = visible_products(visible_categories()).values("pk")
    rows = list(
        ProductVariant.objects.select_related("product")
        .filter(is_active=True, product__in=products)
        .filter(
            Q(sku__iexact=q) | Q(barcode=q) | Q(product__name__icontains=q) | Q(sku__icontains=q)
        )
        .order_by("product__name", "sku")[:20]
    )
    sums = available_online(rows)
    return [
        {
            "variant": v.pk,
            "product": v.product.name,
            "label": services._variant_label(v),
            "sku": v.sku,
            "price": v.price,
            "available": sums.get(v.pk, 0) if v.track_inventory else None,
        }
        for v in rows
    ]


def available_online(variants: list[Any]) -> dict[Any, int]:
    """Stock each tracked variant can still sell online: {variant id: units}."""
    from django.db.models import Sum

    from apps.inventory.models import StockLevel
    from apps.inventory.services import _sellable_batch

    tracked = [v.pk for v in variants if v.track_inventory]
    return {
        r["variant_id"]: max(0, (r["on_hand"] or 0) - (r["reserved"] or 0))
        for r in StockLevel.objects.filter(
            variant_id__in=tracked, location__is_active=True, location__fulfils_online=True
        )
        .filter(_sellable_batch())
        .values("variant_id")
        .annotate(on_hand=Sum("on_hand"), reserved=Sum("reserved"))
    }


def quote(data: dict[str, Any]) -> dict[str, Any]:
    """Live pricing for the new-order form. Nothing is kept."""
    with transaction.atomic():
        sid = transaction.savepoint()
        try:
            cart = _build_cart(data)
            address = data.get("address") if isinstance(data.get("address"), dict) else None
            return services.price_cart(cart, address)
        finally:
            transaction.savepoint_rollback(sid)


@transaction.atomic
def create(actor: User, data: dict[str, Any]) -> Order:
    email = services._guest_email(data.get("email"))
    customer = _customer_for(email)
    cart = _build_cart(data)
    body = {
        "payment_method": data.get("payment_method"),
        "address": data.get("address"),
        "email": email,
        "note": data.get("note"),
        "buyer_gstin": data.get("buyer_gstin"),
        "offline_method": data.get("offline_method"),
        "offline_reference": data.get("offline_reference"),
    }
    order, _ = services.checkout(customer, cart, body, staff=actor)
    cart.delete()
    return order
