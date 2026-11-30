"""Phase 10: coupons and automatic promotions (master prompt §16)."""

# ruff: noqa: F811  (the ``shop`` fixture is imported from the Phase 8 tests)

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.promotions import services as promo
from apps.promotions.models import Coupon, CouponRedemption
from core.tenant_context import tenant_context

from .conftest import host, login
from .test_phase4_builder import owner
from .test_phase5_catalog import call, make_cat, make_product
from .test_phase8_orders import add, checkout, customer, shop, store  # noqa: F401

pytestmark = pytest.mark.django_db


def coupon(client, staff, slug="alpha", **body):
    r = call(client, "post", "/marketing/coupons", staff, {"name": "Offer", **body}, slug=slug)
    assert r.status_code == 201, r.json()
    return r.json()


def apply(client, token, code, slug="alpha"):
    return store(client, "post", "/cart/coupon", token, {"code": code}, slug=slug)


def stocked(client, staff, location, name, price, qty=20, **extra):
    p = make_product(
        client,
        staff,
        name=name,
        status="active",
        variants=[{"sku": name[:3].upper() + "-1", "price": price}],
        **extra,
    )
    call(
        client,
        "post",
        "/inventory/stock/adjust",
        staff,
        {
            "variant": p["variants"][0]["id"],
            "location": location["id"],
            "quantity_change": qty,
            "reason": "found",
        },
    )
    return p


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------
def test_admin_validation_and_lifecycle(client, shop, tenant_a) -> None:
    staff = shop["staff"]
    bad = call(
        client,
        "post",
        "/marketing/coupons",
        staff,
        {"name": "", "kind": "percentage", "value": "150", "code": "x"},
    )
    assert bad.status_code == 400
    assert {"name", "value", "code"} <= set(bad.json()["fields"])
    no_code = call(
        client, "post", "/marketing/coupons", staff, {"name": "N", "kind": "fixed", "value": "5"}
    )
    assert no_code.status_code == 400 and "code" in no_code.json()["fields"]
    no_target = call(
        client,
        "post",
        "/marketing/coupons",
        staff,
        {
            "name": "C",
            "code": "CAT10",
            "kind": "percentage",
            "value": "10",
            "applies_to": "categories",
        },
    )
    assert no_target.json()["fields"] == {"category_ids": ["Choose at least one."]}
    dates = call(
        client,
        "post",
        "/marketing/coupons",
        staff,
        {
            "name": "D",
            "code": "DATES",
            "kind": "fixed",
            "value": "5",
            "starts_at": "2026-12-02T00:00:00+05:30",
            "ends_at": "2026-12-01T00:00:00+05:30",
        },
    )
    assert dates.json()["fields"] == {"ends_at": ["Must be after the start."]}

    c = coupon(client, staff, code=" save 10 ", kind="percentage", value="10")
    assert c["code"] == "SAVE10" and c["status"] == "active"
    dup = call(
        client,
        "post",
        "/marketing/coupons",
        staff,
        {"name": "Again", "code": "save10", "kind": "fixed", "value": "1"},
    )
    assert dup.status_code == 409
    paused = call(client, "patch", f"/marketing/coupons/{c['id']}", staff, {"is_active": False})
    assert paused.json()["status"] == "paused"
    assert call(client, "delete", f"/marketing/coupons/{c['id']}", staff).status_code == 204


def test_codes_belong_to_one_store(client, shop, tenant_a, tenant_b, make_customer) -> None:
    coupon(client, owner(client, "bravo"), slug="bravo", code="BETA50", kind="fixed", value="50")
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"])
    r = apply(client, token, "BETA50")
    assert r.status_code == 400 and r.json()["fields"] == {"code": ["This code is not valid."]}
    shopper = customer(client, make_customer, tenant_a, email="x@example.com")
    assert call(client, "get", "/marketing/coupons", shopper).status_code in (401, 403)


# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------
def test_percentage_with_min_and_cap_flows_into_the_order(
    client, shop, tenant_a, make_customer
) -> None:
    staff = shop["staff"]
    coupon(
        client,
        staff,
        code="TENOFF",
        kind="percentage",
        value="10",
        min_subtotal="500",
        max_discount="60",
        per_customer_limit=1,
    )
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 1)  # 250
    low = apply(client, token, "tenoff")
    assert low.status_code == 400
    assert low.json()["fields"]["code"] == ["Add items worth 250.00 more to use this code."]
    cart = add(client, token, shop["variant"], 2)  # 750
    cart = apply(client, token, "tenoff").json()
    assert (cart["discount_total"], cart["shipping_total"], cart["total"]) == (
        "60.00",  # 75 capped at 60
        "50.00",
        "740.00",
    )
    assert cart["coupon"] == {
        "code": "TENOFF",
        "name": "Offer",
        "description": "",
        "automatic": False,
    }
    assert cart["lines"][0]["discount"] == "60.00"

    order = checkout(client, token).json()["order"]
    assert (order["discount_total"], order["coupon_code"], order["total"]) == (
        "60.00",
        "TENOFF",
        "740.00",
    )
    assert order["lines"][0]["discount_amount"] == "60.00"
    invoice = store(client, "get", f"/account/orders/{order['number']}/invoice", token)
    assert invoice.status_code == 200 and invoice.content.startswith(b"%PDF")
    listed = call(client, "get", "/marketing/coupons", staff).json()["results"][0]
    assert listed["times_used"] == 1 and listed["discount_given"] == "60.00"
    uses = call(client, "get", f"/marketing/coupons/{listed['id']}/redemptions", staff).json()
    assert uses[0]["order_number"] == order["number"]

    # One use per customer.
    add(client, token, shop["variant"], 3)
    again = apply(client, token, "TENOFF")
    assert again.json()["fields"]["code"] == ["You have already used this code."]


def test_coupon_types(client, shop, tenant_a, make_customer) -> None:
    staff, loc = shop["staff"], shop["location"]
    cheap = stocked(client, staff, loc, "Spoon", "40")
    coupon(client, staff, code="FLAT100", kind="fixed", value="100")
    coupon(client, staff, code="SHIPFREE", kind="free_shipping")
    coupon(client, staff, code="B2G1", kind="buy_x_get_y", buy_quantity=2, get_quantity=1)
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 1)  # 250
    add(client, token, cheap["variants"][0]["id"], 2)  # 2 x 40

    flat = apply(client, token, "FLAT100").json()
    assert (flat["subtotal"], flat["discount_total"], flat["total"]) == (
        "330.00",
        "100.00",
        "280.00",
    )
    shares = {ln["sku"]: ln["discount"] for ln in flat["lines"]}
    assert shares == {"MUG": "75.76", "SPO-1": "24.24"}  # proportional, adds up exactly

    ship = apply(client, token, "SHIPFREE").json()
    assert (ship["shipping_discount"], ship["shipping_total"], ship["total"]) == (
        "50.00",
        "0.00",
        "330.00",
    )

    bxgy = apply(client, token, "B2G1").json()
    assert bxgy["discount_total"] == "40.00"  # 3 units: the cheapest one is free
    add(client, token, cheap["variants"][0]["id"], 1)  # 4 units: still one free unit
    assert store(client, "get", "/cart", token).json()["discount_total"] == "40.00"

    removed = store(client, "delete", "/cart/coupon", token).json()
    assert removed["coupon"] is None and removed["discount_total"] == "0.00"


def test_targeted_coupons(client, shop, tenant_a, make_customer) -> None:
    staff, loc = shop["staff"], shop["location"]
    kitchen = make_cat(client, staff, "Kitchen")
    pan = stocked(client, staff, loc, "Pan", "300", primary_category=kitchen["id"])
    coupon(
        client,
        staff,
        code="KITCHEN20",
        kind="percentage",
        value="20",
        applies_to="categories",
        category_ids=[kitchen["id"]],
    )
    coupon(
        client,
        staff,
        code="MUG5",
        kind="fixed",
        value="5",
        applies_to="products",
        product_ids=[shop["product"]["id"]],
    )
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 1)
    assert apply(client, token, "KITCHEN20").json()["fields"]["code"] == [
        "This code does not apply to the items in your cart."
    ]
    add(client, token, pan["variants"][0]["id"], 1)
    cart = apply(client, token, "KITCHEN20").json()
    assert cart["discount_total"] == "60.00"  # 20% of the pan only
    assert {ln["sku"]: ln["discount"] for ln in cart["lines"]} == {"MUG": "0.00", "PAN-1": "60.00"}
    assert apply(client, token, "MUG5").json()["discount_total"] == "5.00"

    # A coupon on a parent category covers products in its sub-categories.
    cookware = make_cat(client, staff, "Cookware", parent=kitchen["id"])
    wok = stocked(client, staff, loc, "Wok", "200", primary_category=cookware["id"])
    add(client, token, wok["variants"][0]["id"], 1)
    cart = apply(client, token, "KITCHEN20").json()
    assert {ln["sku"]: ln["discount"] for ln in cart["lines"]}["WOK-1"] == "40.00"


def test_customer_conditions(client, shop, tenant_a, make_customer) -> None:
    staff = shop["staff"]
    vip = make_customer(tenant_a, "vip@example.com")
    coupon(client, staff, code="VIPONLY", kind="fixed", value="20", customer_ids=[str(vip.pk)])
    by_email = call(
        client,
        "post",
        "/marketing/coupons",
        staff,
        {
            "name": "E",
            "code": "VIPMAIL",
            "kind": "fixed",
            "value": "1",
            "customer_emails": ["VIP@example.com", "ghost@example.com"],
        },
    )
    assert by_email.json()["fields"] == {
        "customer_emails": ["No customer account: ghost@example.com"]
    }
    ok = coupon(
        client, staff, code="VIPMAIL", kind="fixed", value="1", customer_emails=["vip@example.com"]
    )
    assert ok["customer_ids"] == [str(vip.pk)] and ok["customer_emails"] == ["vip@example.com"]
    coupon(client, staff, code="WELCOME", kind="percentage", value="10", first_order_only=True)

    # Guests are asked to sign in for personal offers.
    r = store(client, "post", "/cart/lines", None, {"variant": shop["variant"], "quantity": 1})
    assert r.status_code == 201
    guest = store(client, "post", "/cart/coupon", None, {"code": "WELCOME"})
    assert guest.json()["fields"]["code"] == ["Sign in to use this code."]

    other = customer(client, make_customer, tenant_a, email="other@example.com")
    add(client, other, shop["variant"])
    assert apply(client, other, "VIPONLY").json()["fields"]["code"] == [
        "This code is not available for your account."
    ]
    assert apply(client, other, "WELCOME").json()["discount_total"] == "25.00"
    placed = checkout(client, other)
    assert placed.status_code == 201, placed.json()
    add(client, other, shop["variant"])
    assert apply(client, other, "WELCOME").json()["fields"]["code"] == [
        "This code is for your first order only."
    ]

    vip_token = login(
        client, prefix="/api/v1/store", host_name=host("alpha"), email="vip@example.com"
    ).json()["access_token"]
    add(client, vip_token, shop["variant"])
    assert apply(client, vip_token, "VIPONLY").json()["discount_total"] == "20.00"


def test_automatic_promotion_best_offer_badge_and_expiry(
    client, shop, tenant_a, make_customer
) -> None:
    staff = shop["staff"]
    ends = (timezone.now() + timedelta(hours=6)).isoformat()
    sale = coupon(
        client,
        staff,
        name="Mug flash sale",
        kind="percentage",
        value="20",
        auto_apply=True,
        show_badge=True,
        applies_to="products",
        product_ids=[shop["product"]["id"]],
        ends_at=ends,
    )
    coupon(client, staff, name="Small", kind="fixed", value="10", auto_apply=True)
    cards = store(client, "get", "/catalog/products", None).json()["results"]
    mug = next(c for c in cards if c["id"] == shop["product"]["id"])
    assert mug["promotion"]["label"] == "20% off" and mug["promotion"]["ends_at"]
    detail = store(client, "get", f"/catalog/products/{shop['product']['slug']}", None).json()
    assert detail["promotion"]["label"] == "20% off"

    token = customer(client, make_customer, tenant_a)
    cart = add(client, token, shop["variant"], 2)  # 500: 20% = 100 beats 10
    assert cart["discount_total"] == "100.00"
    assert cart["coupon"]["name"] == "Mug flash sale" and cart["coupon"]["automatic"] is True

    with tenant_context(tenant_a.tenant):
        Coupon.objects.filter(pk=sale["id"]).update(
            starts_at=timezone.now() - timedelta(days=2), ends_at=timezone.now() - timedelta(days=1)
        )
    assert store(client, "get", "/cart", token).json()["discount_total"] == "10.00"
    cards = store(client, "get", "/catalog/products", None).json()["results"]
    assert all(c["promotion"] is None for c in cards)


# ---------------------------------------------------------------------------
# Usage limits, cancellation, refunds
# ---------------------------------------------------------------------------
def test_last_use_cannot_be_taken_twice_and_cancel_gives_it_back(
    client, shop, tenant_a, make_customer
) -> None:
    staff = shop["staff"]
    c = coupon(client, staff, code="ONCE", kind="fixed", value="30", usage_limit=1)
    a = customer(client, make_customer, tenant_a, email="a@example.com")
    b = customer(client, make_customer, tenant_a, email="b@example.com")
    for token in (a, b):
        add(client, token, shop["variant"])
        assert apply(client, token, "ONCE").json()["discount_total"] == "30.00"
    first = checkout(client, a)
    assert first.status_code == 201
    late = checkout(client, b)  # priced with the code, but the last use is gone
    assert late.status_code == 409 and late.json()["code"] == "coupon_unavailable"
    with tenant_context(tenant_a.tenant):
        assert Coupon.objects.get(pk=c["id"]).times_used == 1
        assert CouponRedemption.objects.count() == 1

    number = first.json()["order"]["number"]
    assert store(client, "post", f"/account/orders/{number}/cancel", a, {}).status_code == 200
    with tenant_context(tenant_a.tenant):
        assert Coupon.objects.get(pk=c["id"]).times_used == 0
    assert checkout(client, b).status_code == 201


def test_return_refunds_what_was_paid(client, shop, tenant_a, make_customer) -> None:
    staff = shop["staff"]
    coupon(client, staff, code="HALF", kind="percentage", value="50")
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 2)  # 500 - 250
    apply(client, token, "HALF")
    order = checkout(client, token).json()["order"]
    oid, number, line = order["id"], order["number"], order["lines"][0]["id"]
    call(client, "post", f"/orders/{oid}/shipments", staff, {})
    call(client, "post", f"/orders/{oid}/status", staff, {"status": "delivered"})
    rid = store(
        client,
        "post",
        f"/account/orders/{number}/returns",
        token,
        {"reason": "damaged", "lines": {line: 1}},
    ).json()["returns"][0]["id"]
    call(client, "post", f"/returns/{rid}/approve", staff)
    call(client, "post", f"/returns/{rid}/receive", staff, {"restock": True})
    refunded = call(client, "post", f"/returns/{rid}/refund", staff).json()
    assert refunded["refund_amount"] == "125.00"  # one unit at the discounted price


def test_allocation_adds_up_exactly() -> None:
    items = [
        promo.CartItem(i, i, set(), None, Decimal(p), q)
        for i, (p, q) in enumerate([("33.33", 1), ("33.33", 1), ("33.34", 1)])
    ]
    shares = promo._allocate(Decimal("10.00"), items)
    assert sum(shares.values()) == Decimal("10.00")
    assert all(v <= i.total for i, v in zip(items, shares.values(), strict=True))


# ---------------------------------------------------------------------------
# Abandoned cart reminders
# ---------------------------------------------------------------------------
def test_abandoned_cart_reminders(client, shop, tenant_a, make_customer) -> None:
    import re

    from django.core import mail

    from apps.orders.models import CartLine

    staff = shop["staff"]
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 2)
    later = timezone.now() + timedelta(hours=5)
    with tenant_context(tenant_a.tenant):
        from apps.accounts.models import User

        User.objects.filter(email="buyer@example.com").update(email_verified_at=timezone.now())
    mail.outbox.clear()
    assert promo.send_cart_reminders(now=later) == 0  # off by default

    s = call(
        client,
        "patch",
        "/marketing/settings",
        staff,
        {"abandoned_cart_enabled": True, "abandoned_cart_hours": 4},
    )
    assert s.status_code == 200 and s.json()["abandoned_cart_enabled"] is True
    assert promo.send_cart_reminders(now=timezone.now()) == 0  # not idle long enough yet
    assert promo.send_cart_reminders(now=later) == 1
    body = mail.outbox[-1].body
    assert "Mug" in body and "http://alpha.localhost/cart" in body
    assert promo.send_cart_reminders(now=later) == 0  # once per cart state

    # Unsubscribe from the emailed link (POST from the storefront page).
    unsub = re.search(r"/unsubscribe\?token=(\S+)", body).group(1)
    assert store(client, "post", "/marketing/unsubscribe", None, {"token": "x"}).status_code == 400
    assert (
        store(client, "post", "/marketing/unsubscribe", None, {"token": unsub}).status_code == 204
    )
    with tenant_context(tenant_a.tenant):
        CartLine.objects.update(updated_at=timezone.now())  # the cart changes again
    assert promo.send_cart_reminders(now=later + timedelta(hours=5)) == 0  # opted out
    # The token is bound to its store.
    assert store(
        client, "post", "/marketing/unsubscribe", None, {"token": unsub}, slug="bravo"
    ).status_code in (400, 404)
