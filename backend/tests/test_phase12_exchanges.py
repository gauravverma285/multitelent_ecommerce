"""Phase 12 (4/10): exchanges. A return can be settled with replacement items: the replacement
is reserved first, priced today, paid with the returned items' value, and any difference is paid
by the customer (before dispatch) or refunded when the items come back."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

from decimal import Decimal

import pytest

from apps.orders.models import Order, ReturnRequest
from apps.payments.models import Refund
from core.tenant_context import tenant_context

from .test_phase5_catalog import call, make_product, owner, setup  # noqa: F401
from .test_phase8_orders import add, checkout, customer, on_hand, shop, store  # noqa: F401
from .test_phase12_deposits import pay

pytestmark = pytest.mark.django_db


@pytest.fixture
def tee(client, shop, setup):
    """A tee: red S (500), red M (500, 2 in stock), red L (700) and blue L (700, none)."""
    staff = shop["staff"]
    p = make_product(
        client,
        staff,
        name="Tee",
        type="variable",
        status="active",
        primary_category=setup["polo"]["id"],
        variant_attributes=["color", "size"],
        attributes={"fabric": "Cotton"},
        variants=[
            {"sku": "TEE-S", "price": "500", "options": {"color": "red", "size": "s"}},
            {"sku": "TEE-M", "price": "500", "options": {"color": "red", "size": "m"}},
            {"sku": "TEE-L", "price": "700", "options": {"color": "red", "size": "l"}},
            {"sku": "TEE-XL", "price": "700", "options": {"color": "blue", "size": "l"}},
        ],
    )
    ids = {v["sku"]: v["id"] for v in p["variants"]}
    for sku, qty in (("TEE-S", 5), ("TEE-M", 2), ("TEE-L", 5)):
        r = call(
            client,
            "post",
            "/inventory/stock/adjust",
            staff,
            {
                "variant": ids[sku],
                "location": shop["location"]["id"],
                "quantity_change": qty,
                "reason": "found",
            },
        )
        assert r.status_code == 201, r.json()
    call(client, "patch", "/settings/checkout", staff, {"allow_exchanges": True})
    return ids


def delivered_order(client, shop, tenant_a, make_customer, variant, email="ex@example.com"):
    """A paid online order of one tee (+ 50 shipping), delivered."""
    token = customer(client, make_customer, tenant_a, email=email)
    add(client, token, variant, 1)
    r = checkout(client, token, "razorpay")
    assert r.status_code == 201, r.json()
    number = r.json()["order"]["number"]
    sim = store(client, "post", f"/account/orders/{number}/simulate-payment", token).json()
    o = store(client, "post", f"/account/orders/{number}/verify-payment", token, sim).json()
    staff = shop["staff"]
    assert call(client, "post", f"/orders/{o['id']}/shipments", staff, {}).status_code == 201
    d = call(client, "post", f"/orders/{o['id']}/status", staff, {"status": "delivered"})
    assert d.status_code == 200, d.json()
    return token, number, o


def ask_exchange(client, token, number, line, variant, **extra):
    return store(
        client,
        "post",
        f"/account/orders/{number}/returns",
        token,
        {
            "reason": "size_fit",
            "lines": {line: 1},
            "resolution": "exchange",
            "exchange_items": [{"variant": variant, "quantity": 1}],
            **extra,
        },
    )


def test_exchange_for_a_dearer_item_waits_for_the_difference(
    client, shop, tenant_a, make_customer, tee
) -> None:
    staff = shop["staff"]
    token, number, o = delivered_order(client, shop, tenant_a, make_customer, tee["TEE-S"])
    line = o["lines"][0]["id"]

    # The customer sees what they can swap to: the same product, today's price and stock.
    opts = store(client, "get", f"/account/orders/{number}/exchange-options", token).json()
    assert {x["sku"]: (x["price"], x["available"]) for x in opts}["TEE-L"] == ("700.00", 5)
    # Only variants of the products on the order.
    bad = ask_exchange(client, token, number, line, shop["variant"])
    assert bad.status_code == 400 and "exchange_items" in bad.json()["fields"]

    r = ask_exchange(client, token, number, line, tee["TEE-L"])
    assert r.status_code == 201, r.json()
    rr = r.json()["returns"][0]
    assert rr["resolution"] == "exchange" and rr["exchange_items"][0]["sku"] == "TEE-L"

    before_l = on_hand(tenant_a, tee["TEE-L"])
    a = call(client, "post", f"/returns/{rr['id']}/approve", staff, {})
    assert a.status_code == 200, a.json()
    assert a.json()["status"] == "approved" and a.json()["exchange_credit"] == "500.00"
    repl_number = a.json()["replacement_order"]
    assert on_hand(tenant_a, tee["TEE-L"]) == before_l - 1  # reserved and committed at once

    repl = store(client, "get", f"/account/orders/{repl_number}", token).json()
    assert repl["exchange_for"] == number and repl["channel"] == "exchange"
    assert repl["total"] == "700.00" and repl["shipping_total"] == "0.00"
    assert repl["status"] == "confirmed" and repl["payment_status"] == "partially_paid"
    assert repl["amount_to_pay"] == "200.00"
    # Not dispatched before the difference is paid, whatever the store's balance setting.
    call(client, "patch", "/settings/checkout", staff, {"balance_due": "on_delivery"})
    blocked = call(client, "post", f"/orders/{repl['id']}/shipments", staff, {})
    assert blocked.status_code == 409 and blocked.json()["code"] == "balance_due"
    # The customer cannot cancel a replacement themselves.
    c = store(client, "post", f"/account/orders/{repl_number}/cancel", token, {})
    assert c.status_code == 409

    amount, paid = pay(client, token, repl_number)
    assert amount == 20000 and paid["payment_status"] == "paid"
    assert call(client, "post", f"/orders/{repl['id']}/shipments", staff, {}).status_code == 201

    # Returned items back: nothing to refund (the credit was used in full).
    before_s = on_hand(tenant_a, tee["TEE-S"])
    rec = call(client, "post", f"/returns/{rr['id']}/receive", staff, {"restock": True})
    assert rec.json()["status"] == "exchanged" and rec.json()["refund_amount"] is None
    assert on_hand(tenant_a, tee["TEE-S"]) == before_s + 1
    with tenant_context(tenant_a.tenant):
        original = Order.objects.get(number=number)
        assert original.refunded_total == 0
    # Only the shipping is left to refund on the original: the credit is in use.
    too_much = call(client, "post", f"/orders/{o['id']}/refund", staff, {"amount": "50.01"})
    assert too_much.status_code == 400
    # A refund return cannot be asked twice for the same unit.
    again = ask_exchange(client, token, number, line, tee["TEE-L"])
    assert again.status_code in (400, 409)


def test_exchange_for_a_cheaper_item_refunds_the_rest_on_receipt(
    client, shop, tenant_a, make_customer, tee
) -> None:
    staff = shop["staff"]
    token, number, o = delivered_order(client, shop, tenant_a, make_customer, tee["TEE-L"])
    line = o["lines"][0]["id"]
    rr = ask_exchange(client, token, number, line, tee["TEE-S"]).json()["returns"][0]
    a = call(client, "post", f"/returns/{rr['id']}/approve", staff, {}).json()
    assert a["exchange_credit"] == "700.00"
    repl = store(client, "get", f"/account/orders/{a['replacement_order']}", token).json()
    assert repl["payment_status"] == "paid" and repl["amount_to_pay"] is None
    assert repl["payment_method"] == "credit"

    rec = call(client, "post", f"/returns/{rr['id']}/receive", staff, {"restock": True}).json()
    assert rec["status"] == "exchanged" and rec["refund_amount"] == "200.00"
    with tenant_context(tenant_a.tenant):
        original = Order.objects.get(number=number)
        assert original.refunded_total == Decimal("200.00")
        assert Refund.objects.get(payment__order=original).amount == Decimal("200.00")

    # The replacement is cancelled after the items came back: its credit (500) is refunded to
    # the original payment, which was 750 in all (700 + 50 shipping).
    c = call(client, "post", f"/orders/{repl['id']}/cancel", staff, {"reason": "Customer asked"})
    assert c.status_code == 200, c.json()
    with tenant_context(tenant_a.tenant):
        original.refresh_from_db()
        assert original.refunded_total == Decimal("700.00")
        assert ReturnRequest.objects.get(pk=rr["id"]).status == "exchanged"


def test_equal_exchange_cancelled_before_the_items_come_back(
    client, shop, tenant_a, make_customer, tee
) -> None:
    staff = shop["staff"]
    token, number, o = delivered_order(client, shop, tenant_a, make_customer, tee["TEE-S"])
    line = o["lines"][0]["id"]
    rr = ask_exchange(client, token, number, line, tee["TEE-M"]).json()["returns"][0]
    before_m = on_hand(tenant_a, tee["TEE-M"])
    a = call(client, "post", f"/returns/{rr['id']}/approve", staff, {}).json()
    repl_number = a["replacement_order"]
    repl = store(client, "get", f"/account/orders/{repl_number}", token).json()
    assert repl["status"] == "confirmed" and repl["payment_status"] == "paid"
    assert on_hand(tenant_a, tee["TEE-M"]) == before_m - 1

    c = call(client, "post", f"/returns/{rr['id']}/cancel-exchange", staff, {"reason": "Kept"})
    assert c.status_code == 200, c.json()
    assert c.json()["status"] == "cancelled"
    assert on_hand(tenant_a, tee["TEE-M"]) == before_m  # the replacement stock went back
    with tenant_context(tenant_a.tenant):
        original = Order.objects.get(number=number)
        assert original.refunded_total == 0
        assert not Refund.objects.filter(payment__order=original).exists()
    # The full payment can be refunded again, and the item can be returned again.
    detail = call(client, "get", f"/orders/{o['id']}", staff).json()
    assert any("cancelled" in e["message"] for e in detail["events"])
    again = store(
        client,
        "post",
        f"/account/orders/{number}/returns",
        token,
        {"reason": "damaged", "lines": {line: 1}},
    )
    assert again.status_code == 201, again.json()
    full = call(client, "post", f"/orders/{o['id']}/refund", staff, {"amount": "550"})
    assert full.status_code == 200, full.json()


def test_approval_fails_cleanly_without_stock_and_staff_can_choose(
    client, shop, tenant_a, make_customer, tee
) -> None:
    staff = shop["staff"]
    token, number, o = delivered_order(client, shop, tenant_a, make_customer, tee["TEE-S"])
    line = o["lines"][0]["id"]
    rr = ask_exchange(client, token, number, line, tee["TEE-XL"]).json()["returns"][0]
    with tenant_context(tenant_a.tenant):
        orders_before = Order.objects.count()
    r = call(client, "post", f"/returns/{rr['id']}/approve", staff, {})
    assert r.status_code == 409 and r.json()["code"] == "out_of_stock"
    with tenant_context(tenant_a.tenant):
        assert Order.objects.count() == orders_before
        assert ReturnRequest.objects.get(pk=rr["id"]).status == "requested"

    # Staff pick another size at approval instead.
    opts = call(client, "get", f"/returns/{rr['id']}/exchange-options", staff).json()
    assert {x["sku"] for x in opts} >= {"TEE-M", "TEE-L"}
    r = call(
        client,
        "post",
        f"/returns/{rr['id']}/approve",
        staff,
        {"exchange_items": [{"variant": tee["TEE-M"], "quantity": 1}]},
    )
    assert r.status_code == 200, r.json()
    assert r.json()["exchange_items"][0]["sku"] == "TEE-M"

    # A refund request can be settled as an exchange by staff too, even with exchanges off.
    call(client, "patch", "/settings/checkout", staff, {"allow_exchanges": False})
    token2, number2, o2 = delivered_order(
        client, shop, tenant_a, make_customer, tee["TEE-S"], email="ex2@example.com"
    )
    line2 = o2["lines"][0]["id"]
    off = ask_exchange(client, token2, number2, line2, tee["TEE-M"])
    assert off.status_code == 409 and off.json()["code"] == "exchanges_off"
    rr2 = store(
        client,
        "post",
        f"/account/orders/{number2}/returns",
        token2,
        {"reason": "size_fit", "lines": {line2: 1}},
    ).json()["returns"][0]
    r = call(
        client,
        "post",
        f"/returns/{rr2['id']}/approve",
        staff,
        {"resolution": "exchange", "exchange_items": [{"variant": tee["TEE-L"], "quantity": 1}]},
    )
    assert r.status_code == 200, r.json()
    assert r.json()["resolution"] == "exchange" and r.json()["replacement_order"]


def test_exchanges_are_private_to_the_store(
    client, shop, tenant_a, tenant_b, make_customer, tee
) -> None:
    token, number, o = delivered_order(client, shop, tenant_a, make_customer, tee["TEE-S"])
    rr = ask_exchange(client, token, number, o["lines"][0]["id"], tee["TEE-L"]).json()["returns"][0]
    b_staff = owner(client, "bravo")
    assert (
        call(client, "get", f"/returns/{rr['id']}/exchange-options", b_staff, slug="bravo")
    ).status_code == 404
    assert (
        call(client, "post", f"/returns/{rr['id']}/approve", b_staff, {}, slug="bravo")
    ).status_code == 404
    other = customer(client, make_customer, tenant_a, email="other@example.com")
    assert (
        store(client, "get", f"/account/orders/{number}/exchange-options", other).status_code == 404
    )
