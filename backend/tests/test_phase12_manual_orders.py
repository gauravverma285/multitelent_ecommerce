"""Phase 12 (2/10): staff create orders for customers (phone or email orders)."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core import mail
from django.utils import timezone

from apps.orders.models import Cart, Order
from apps.payments.models import Payment
from core.tenant_context import tenant_context

from .test_phase3_rbac import make_staff, token_for
from .test_phase5_catalog import call
from .test_phase8_orders import ADDRESS, add, checkout, customer, on_hand, shop, store  # noqa: F401

pytestmark = pytest.mark.django_db
NEW = "phone.buyer@example.com"


def body(shop, method="cod", email=NEW, qty=2, **extra):
    return {
        "email": email,
        "lines": [{"variant": shop["variant"], "quantity": qty}],
        "address": ADDRESS,
        "payment_method": method,
        **extra,
    }


def create(client, staff, data):
    return call(client, "post", "/orders/manual", staff, data)


def test_item_search_shows_sellable_stock(client, shop, tenant_a) -> None:
    r = call(client, "get", "/orders/manual/items?q=mu", shop["staff"])
    assert r.status_code == 200, r.json()
    assert [(x["sku"], x["price"], x["available"]) for x in r.json()] == [("MUG", "250.00", 5)]
    assert call(client, "get", "/orders/manual/items?q=", shop["staff"]).json() == []


def test_quote_prices_like_checkout_and_keeps_nothing(client, shop, tenant_a) -> None:
    r = call(client, "post", "/orders/manual/quote", shop["staff"], body(shop, qty=2))
    assert r.status_code == 200, r.json()
    q = r.json()
    assert (q["subtotal"], q["shipping_total"], q["total"]) == ("500.00", "50.00", "550.00")
    assert q["lines"][0]["sku"] == "MUG" and q["problems"] == []
    with tenant_context(tenant_a.tenant):
        assert not Cart.objects.exists()


def test_cod_order_for_an_existing_customer_leaves_their_cart_alone(
    client, shop, tenant_a, make_customer, django_capture_on_commit_callbacks
) -> None:
    token = customer(client, make_customer, tenant_a, email="regular@example.com")
    add(client, token, shop["variant"], 1)  # what they are browsing themselves
    with django_capture_on_commit_callbacks(execute=True):
        r = create(client, shop["staff"], body(shop, "cod", email="Regular@Example.com"))
    assert r.status_code == 201, r.json()
    o = r.json()
    assert o["channel"] == "manual" and o["status"] == "confirmed"
    assert o["payment_status"] == "cod_pending" and o["total"] == "550.00"
    assert any(e["message"] == "Order created by the store." for e in o["events"])
    assert on_hand(tenant_a, shop["variant"]) == 3
    # It is in their account; their own cart is untouched.
    mine = store(client, "get", "/account/orders", token).json()["results"]
    assert [x["number"] for x in mine] == [o["number"]]
    assert store(client, "get", "/cart", token).json()["item_count"] == 1
    sent = [m for m in mail.outbox if o["number"] in m.subject]
    assert len(sent) == 1 and sent[0].to == ["regular@example.com"]
    assert f"/account/orders/{o['number']}" in sent[0].body
    with tenant_context(tenant_a.tenant):
        order = Order.objects.get(number=o["number"])
        assert order.created_by_id is not None and order.customer is not None


def test_payment_link_for_someone_new_is_paid_through_the_private_link(
    client, shop, tenant_a, django_capture_on_commit_callbacks
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        r = create(client, shop["staff"], body(shop, "razorpay"))
    assert r.status_code == 201, r.json()
    o = r.json()
    number = o["number"]
    assert o["status"] == "pending_payment" and o["payment_status"] == "unpaid"
    with tenant_context(tenant_a.tenant):
        order = Order.objects.get(number=number)
        assert order.customer_id is None and order.email == NEW
        hold = order.reservation_expires_at - timezone.now()
        assert timedelta(hours=47) < hold <= timedelta(hours=48)
        assert not order.payments.exists()  # nothing is charged until the customer pays
    sent = [m for m in mail.outbox if number in m.subject]
    assert len(sent) == 1 and "waiting for payment" in sent[0].body
    key = re.search(rf"/order/{number}\?key=(\S+)", sent[0].body).group(1)

    q = f"/guest-orders/{number}"
    params = store(client, "post", f"{q}/pay?key={key}").json()
    assert params["amount"] == 55000
    sim = store(client, "post", f"{q}/simulate-payment?key={key}").json()
    paid = store(client, "post", f"{q}/verify-payment?key={key}", None, sim)
    assert paid.status_code == 200, paid.json()
    assert paid.json()["status"] == "confirmed" and paid.json()["payment_status"] == "paid"


def test_paid_offline_needs_a_method_and_is_recorded(client, shop, tenant_a) -> None:
    missing = create(client, shop["staff"], body(shop, "offline"))
    assert missing.status_code == 400 and "offline_method" in missing.json()["fields"]
    r = create(
        client,
        shop["staff"],
        body(shop, "offline", offline_method="Bank transfer", offline_reference="UTR-55"),
    )
    assert r.status_code == 201, r.json()
    o = r.json()
    assert o["status"] == "confirmed" and o["payment_status"] == "paid"
    assert any(
        "Paid offline (Bank transfer, reference UTR-55)" in e["message"] for e in o["events"]
    )
    with tenant_context(tenant_a.tenant):
        p = Payment.objects.get(order__number=o["number"])
        assert (p.method, p.status, p.amount) == ("offline", "paid", Decimal("550.00"))
    # Refunds of an offline payment are recorded as paid back by hand.
    refund = call(
        client, "post", f"/orders/{o['id']}/refund", shop["staff"], {"amount": "100", "reason": "x"}
    )
    assert refund.status_code == 200 and refund.json()["refunded_total"] == "100.00"


def test_shoppers_cannot_pay_offline_and_orders_need_a_valid_basket(
    client, shop, tenant_a, make_customer
) -> None:
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 1)
    r = checkout(client, token, "offline")
    assert r.status_code == 400 and "payment_method" in r.json()["fields"]
    empty = create(client, shop["staff"], {**body(shop), "lines": []})
    assert empty.status_code == 400
    sold_out = create(client, shop["staff"], body(shop, qty=50))
    assert sold_out.status_code == 409
    with tenant_context(tenant_a.tenant):
        assert not Order.objects.filter(channel="manual").exists()
        assert Cart.objects.count() == 1  # only the shopper's own cart


def test_creating_orders_needs_its_own_permission(client, shop, tenant_a) -> None:
    make_staff(tenant_a.tenant, "viewer@alpha.test", grants={"orders.order.view": "all"})
    viewer = token_for(client, "viewer@alpha.test")
    assert create(client, viewer, body(shop)).status_code == 403
    assert call(client, "post", "/orders/manual/quote", viewer, body(shop)).status_code == 403
    make_staff(
        tenant_a.tenant,
        "phone@alpha.test",
        grants={"orders.order.view": "all", "orders.order.create": "all"},
    )
    clerk = token_for(client, "phone@alpha.test")
    assert create(client, clerk, body(shop)).status_code == 201


def test_a_customer_of_another_store_is_treated_as_new(
    client, shop, tenant_a, tenant_b, make_customer
) -> None:
    make_customer(tenant_b, "elsewhere@example.com")
    r = create(client, shop["staff"], body(shop, email="elsewhere@example.com"))
    assert r.status_code == 201, r.json()
    with tenant_context(tenant_a.tenant):
        assert Order.objects.get(number=r.json()["number"]).customer_id is None
    with tenant_context(tenant_b.tenant):
        assert not Order.objects.exists()
