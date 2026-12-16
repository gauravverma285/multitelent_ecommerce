# ruff: noqa: F811  (pytest fixtures imported from other test modules)
"""Phase 12 (1/10): when one marketplace seller rejects their part of an order, their items are
cancelled and refunded automatically; the rest of the order goes on."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.orders.models import Order, OrderLine
from apps.payments.models import Payment, Refund
from core.tenant_context import tenant_context

from .test_phase5_catalog import call
from .test_phase8_orders import add, checkout, customer, on_hand, shop, store  # noqa: F401
from .test_phase9_marketplace import market, onboard, seller_call, seller_product  # noqa: F401

pytestmark = pytest.mark.django_db


def _two_seller_order(client, market, tenant_a, make_customer, method="cod"):
    staff = market["staff"]
    a = onboard(client, staff, tenant_a)
    pa = seller_product(client, a["token"])
    call(client, "post", f"/marketplace/product-approvals/{pa['id']}/approve", staff)
    token = customer(client, make_customer, tenant_a)
    add(client, token, market["variant"], 1)  # the store's own mug, 250
    add(client, token, pa["variants"][0]["id"], 2)  # the seller's vase, 2 x 1000
    r = checkout(client, token, method)
    assert r.status_code == 201, r.json()
    number = r.json()["order"]["number"]
    if method == "razorpay":
        sim = store(client, "post", f"/account/orders/{number}/simulate-payment", token).json()
        v = store(client, "post", f"/account/orders/{number}/verify-payment", token, sim)
        assert v.status_code == 200, v.json()
    so = seller_call(client, "get", "/orders", a["token"]).json()["results"][0]
    vase = pa["variants"][0]["id"]
    return {"seller": a, "vase": vase, "token": token, "number": number, "so": so}


def _order(tenant, number) -> Order:
    with tenant_context(tenant.tenant):
        return Order.objects.get(number=number)


def _reject(client, ctx):
    r = seller_call(
        client,
        "post",
        f"/orders/{ctx['so']['id']}/reject",
        ctx["seller"]["token"],
        {"reason": "Kiln broke"},
    )
    assert r.status_code == 200 and r.json()["status"] == "rejected", r.json()


def test_paid_online_order_refunds_only_the_rejected_sellers_items(
    client,
    market,
    tenant_a,
    make_customer,
) -> None:
    ctx = _two_seller_order(client, market, tenant_a, make_customer, "razorpay")
    before = _order(tenant_a, ctx["number"])
    assert before.payment_status == "paid" and before.total == Decimal("2250.00")
    assert on_hand(tenant_a, ctx["vase"]) == 3

    _reject(client, ctx)

    order = _order(tenant_a, ctx["number"])
    assert order.status == "confirmed"  # the store's mug still ships
    assert order.refunded_total == Decimal("2000.00") == order.cancelled_total
    assert order.payment_status == "partially_refunded"
    assert order.amount_due == Decimal("250.00")
    assert on_hand(tenant_a, ctx["vase"]) == 5  # restocked
    with tenant_context(tenant_a.tenant):
        vase = OrderLine.objects.get(order=order, sku="VAS-S")
        assert vase.cancelled_quantity == 2 and vase.to_ship == 0
        refunds = list(Refund.objects.filter(payment__order=order))
        assert [r.amount for r in refunds] == [Decimal("2000.00")]
        paid = sum(p.amount for p in Payment.objects.filter(order=order))
        assert sum(r.amount for r in refunds) <= paid

    # The customer is told, with the amount.
    detail = store(client, "get", f"/account/orders/{ctx['number']}", ctx["token"]).json()
    assert any("2000.00 refunded" in e["message"] for e in detail["events"]), detail["events"]

    # Shipping the rest completes the order: the cancelled units are not "left to ship".
    staff = market["staff"]
    left = call(client, "post", f"/orders/{order.pk}/shipments", staff, {})
    assert left.status_code == 201, left.json()
    assert _order(tenant_a, ctx["number"]).status == "shipped"
    too_many = call(
        client, "post", f"/orders/{order.pk}/shipments", staff, {"lines": {str(vase.pk): 1}}
    )
    assert too_many.status_code == 409  # nothing left: the order is shipped


def test_cod_order_collects_less_and_later_full_cancel_refunds_nothing_twice(
    client,
    market,
    tenant_a,
    make_customer,
) -> None:
    ctx = _two_seller_order(client, market, tenant_a, make_customer, "cod")
    _reject(client, ctx)
    order = _order(tenant_a, ctx["number"])
    assert order.payment_status == "cod_pending" and order.refunded_total == 0
    assert order.cancelled_total == Decimal("2000.00")
    with tenant_context(tenant_a.tenant):
        cod = Payment.objects.get(order=order)
        assert cod.status == "pending_cod" and cod.amount == Decimal("250.00")
    detail = store(client, "get", f"/account/orders/{ctx['number']}", ctx["token"]).json()
    assert any("amount to pay on delivery" in e["message"] for e in detail["events"])

    # The store cancels the rest: stock is restocked once, nothing is charged.
    mug = market["variant"]
    mug_before = on_hand(tenant_a, mug)
    r = call(
        client, "post", f"/orders/{order.pk}/cancel", market["staff"], {"reason": "Customer asked"}
    )
    assert r.status_code == 200, r.json()
    assert on_hand(tenant_a, mug) == mug_before + 1
    assert on_hand(tenant_a, ctx["vase"]) == 5  # not restocked a second time
    order = _order(tenant_a, ctx["number"])
    assert order.status == "cancelled" and order.payment_status == "void"


def test_reject_after_the_rest_was_shipped_completes_the_order(
    client,
    market,
    tenant_a,
    make_customer,
) -> None:
    ctx = _two_seller_order(client, market, tenant_a, make_customer, "razorpay")
    order = _order(tenant_a, ctx["number"])
    with tenant_context(tenant_a.tenant):
        mug_line = OrderLine.objects.get(order=order, sku="MUG")
    shipped = call(
        client,
        "post",
        f"/orders/{order.pk}/shipments",
        market["staff"],
        {"lines": {str(mug_line.pk): 1}},
    )
    assert shipped.status_code == 201
    assert _order(tenant_a, ctx["number"]).status == "partially_fulfilled"
    _reject(client, ctx)
    order = _order(tenant_a, ctx["number"])
    assert order.status == "shipped" and order.refunded_total == Decimal("2000.00")


def test_other_store_cannot_see_the_cancellation(
    client,
    market,
    tenant_a,
    tenant_b,
    make_customer,
) -> None:
    ctx = _two_seller_order(client, market, tenant_a, make_customer, "cod")
    _reject(client, ctx)
    with tenant_context(tenant_b.tenant):
        assert not Order.objects.filter(number=ctx["number"]).exists()
        assert not Refund.objects.exists()
