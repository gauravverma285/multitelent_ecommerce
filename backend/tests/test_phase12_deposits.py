"""Phase 12 (3/10): partial payments. Made-to-order items take a deposit online; the balance is
paid before dispatch (or collected on delivery), and refunds never pass what was paid."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

from decimal import Decimal

import pytest
from django.core import mail

from apps.orders.models import Order, OrderInstallment
from apps.payments.models import Payment, Refund
from core.tenant_context import tenant_context

from .test_phase5_catalog import call, make_product
from .test_phase8_orders import add, checkout, customer, shop, store  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def vase(client, shop):
    """A made-to-order vase: 900, 40% deposit. With shipping 50 the order is 950,
    the deposit 360 + 50 = 410 and the balance 540."""
    p = make_product(
        client,
        shop["staff"],
        name="Custom Vase",
        status="active",
        is_made_to_order=True,
        lead_time_days=10,
        deposit_percent=40,
        variants=[{"sku": "VASE", "price": "900"}],
    )
    vid = p["variants"][0]["id"]
    r = call(
        client,
        "post",
        "/inventory/stock/adjust",
        shop["staff"],
        {
            "variant": vid,
            "location": shop["location"]["id"],
            "quantity_change": 3,
            "reason": "found",
        },
    )
    assert r.status_code == 201, r.json()
    return vid


def pay(client, token, number):
    """Pay what is due now with the simulator: what the storefront's Pay button does."""
    params = store(client, "post", f"/account/orders/{number}/pay", token)
    assert params.status_code == 200, params.json()
    sim = store(client, "post", f"/account/orders/{number}/simulate-payment", token).json()
    v = store(client, "post", f"/account/orders/{number}/verify-payment", token, sim)
    assert v.status_code == 200, v.json()
    return params.json()["amount"], v.json()


def deposit_order(client, tenant_a, make_customer, vase):
    token = customer(client, make_customer, tenant_a)
    add(client, token, vase, 1)
    cart = store(client, "get", "/cart", token).json()
    assert cart["total"] == "950.00" and cart["deposit_now"] == "410.00"
    r = checkout(client, token, "razorpay")
    assert r.status_code == 201, r.json()
    assert r.json()["payment"]["amount"] == 41000  # the deposit, in paise
    number = r.json()["order"]["number"]
    sim = store(client, "post", f"/account/orders/{number}/simulate-payment", token).json()
    o = store(client, "post", f"/account/orders/{number}/verify-payment", token, sim).json()
    return token, number, o


def test_deposit_then_balance_before_dispatch(client, shop, tenant_a, make_customer, vase) -> None:
    token, number, o = deposit_order(client, tenant_a, make_customer, vase)
    assert o["status"] == "confirmed" and o["payment_status"] == "partially_paid"
    assert [(i["kind"], i["amount"], i["status"]) for i in o["installments"]] == [
        ("deposit", "410.00", "paid"),
        ("balance", "540.00", "due"),
    ]
    assert o["amount_to_pay"] == "540.00"
    assert o["downloads"] == []

    # Not dispatched before the balance is paid (the store's default rule).
    oid = o["id"]
    blocked = call(client, "post", f"/orders/{oid}/shipments", shop["staff"], {})
    assert blocked.status_code == 409 and blocked.json()["code"] == "balance_due"
    forced = call(client, "post", f"/orders/{oid}/status", shop["staff"], {"status": "delivered"})
    assert forced.status_code in (400, 409)

    amount, paid = pay(client, token, number)
    assert amount == 54000
    assert paid["payment_status"] == "paid" and paid["amount_to_pay"] is None
    assert paid["paid_at"] is not None
    assert any("Balance of INR 540.00 received" in e["message"] for e in paid["events"])
    shipped = call(client, "post", f"/orders/{oid}/shipments", shop["staff"], {})
    assert shipped.status_code == 201, shipped.json()

    # Refunds go across both payments, newest first, and never past what was paid.
    too_much = call(client, "post", f"/orders/{oid}/refund", shop["staff"], {"amount": "950.01"})
    assert too_much.status_code == 400
    r = call(client, "post", f"/orders/{oid}/refund", shop["staff"], {"amount": "600"})
    assert r.status_code == 200, r.json()
    with tenant_context(tenant_a.tenant):
        order = Order.objects.get(number=number)
        by_payment = sorted(
            (rf.payment.amount, rf.amount) for rf in Refund.objects.filter(payment__order=order)
        )
        assert by_payment == [
            (Decimal("410.00"), Decimal("60.00")),
            (Decimal("540.00"), Decimal("540.00")),
        ]
        assert order.refunded_total == Decimal("600.00")
        assert order.payment_status == "partially_refunded"


def test_cod_is_refused_and_cancelling_refunds_only_the_deposit(
    client, shop, tenant_a, make_customer, vase
) -> None:
    token = customer(client, make_customer, tenant_a, email="cod@example.com")
    add(client, token, vase, 1)
    r = checkout(client, token, "cod")
    assert r.status_code == 409 and r.json()["code"] == "deposit_needs_online"

    token, number, o = deposit_order(client, tenant_a, make_customer, vase)
    c = call(client, "post", f"/orders/{o['id']}/cancel", shop["staff"], {"reason": "Kiln broke"})
    assert c.status_code == 200, c.json()
    with tenant_context(tenant_a.tenant):
        order = Order.objects.get(number=number)
        assert order.refunded_total == Decimal("410.00")
        assert order.payment_status == "refunded"
        assert set(order.installments.values_list("status", flat=True)) == {"paid", "cancelled"}
    # Nothing can be paid on a cancelled order.
    assert store(client, "post", f"/account/orders/{number}/pay", token).status_code == 409


def test_balance_collected_on_delivery(client, shop, tenant_a, make_customer, vase) -> None:
    r = call(client, "patch", "/settings/checkout", shop["staff"], {"balance_due": "on_delivery"})
    assert r.status_code == 200 and r.json()["balance_due"] == "on_delivery"
    _, number, o = deposit_order(client, tenant_a, make_customer, vase)
    oid = o["id"]
    assert call(client, "post", f"/orders/{oid}/shipments", shop["staff"], {}).status_code == 201
    d = call(client, "post", f"/orders/{oid}/status", shop["staff"], {"status": "delivered"})
    assert d.status_code == 200, d.json()
    assert d.json()["payment_status"] == "paid"
    with tenant_context(tenant_a.tenant):
        p = Payment.objects.get(order__number=number, method="cod")
        assert (p.status, p.amount) == ("collected", Decimal("540.00"))


def test_staff_record_the_balance_and_send_reminders(
    client, shop, tenant_a, make_customer, vase, django_capture_on_commit_callbacks
) -> None:
    _, number, o = deposit_order(client, tenant_a, make_customer, vase)
    oid = o["id"]
    with django_capture_on_commit_callbacks(execute=True):
        r = call(client, "post", f"/orders/{oid}/balance/remind", shop["staff"])
    assert r.status_code == 200, r.json()
    sent = [m for m in mail.outbox if "Balance due" in m.subject]
    assert len(sent) == 1 and "INR 540.00" in sent[0].body
    assert f"/account/orders/{number}" in sent[0].body

    missing = call(client, "post", f"/orders/{oid}/balance/paid-offline", shop["staff"], {})
    assert missing.status_code == 400
    r = call(
        client,
        "post",
        f"/orders/{oid}/balance/paid-offline",
        shop["staff"],
        {"method": "UPI", "reference": "UPI-77"},
    )
    assert r.status_code == 200 and r.json()["payment_status"] == "paid"
    again = call(
        client, "post", f"/orders/{oid}/balance/paid-offline", shop["staff"], {"method": "UPI"}
    )
    assert again.status_code == 409


def test_items_without_a_deposit_are_paid_in_full_upfront(
    client, shop, tenant_a, make_customer, vase
) -> None:
    token = customer(client, make_customer, tenant_a)
    add(client, token, vase, 1)  # 900 at 40% -> 360
    add(client, token, shop["variant"], 1)  # mug 250, in full
    cart = store(client, "get", "/cart", token).json()
    # 1150 subtotal: free shipping from 1000.
    assert cart["total"] == "1150.00" and cart["deposit_now"] == "610.00"
    with tenant_context(tenant_a.tenant):
        assert not OrderInstallment.objects.exists()


def test_deposit_percent_is_validated(client, shop) -> None:
    r = call(
        client,
        "post",
        "/catalog/products",
        shop["staff"],
        {
            "name": "Too Much",
            "type": "simple",
            "fulfilment": "physical",
            "deposit_percent": 95,
            "variants": [{"sku": "TM", "price": "10"}],
        },
    )
    assert r.status_code == 400 and "deposit_percent" in r.json()["fields"]
