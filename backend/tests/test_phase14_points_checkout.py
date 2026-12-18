"""Phase 14 step 2: spending loyalty points at checkout."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import threading
from decimal import Decimal

import pytest
from django.db import connection

from apps.accounts.models import User
from apps.loyalty import services as loyalty
from apps.loyalty.models import LoyaltyAccount, PointsEntry
from apps.orders.models import Order
from core.tenant_context import tenant_context

from .test_phase5_catalog import call
from .test_phase8_orders import add, checkout, customer, shop, store  # noqa: F401
from .test_phase9_marketplace import onboard, seller_product
from .test_phase11_gst import enable_gst, set_rate
from .test_phase13_couriers import enable
from .test_phase14_loyalty import deliver, staff_user

pytestmark = pytest.mark.django_db


def setup(client, staff, tenant, make_plan, modules=("loyalty",), **rules):
    enable(tenant, make_plan, modules=modules, name="points")
    body = {
        "points_per_100": "1",
        "point_value": "1",
        "min_redeem_points": 100,
        "max_redeem_percent": 50,
        **rules,
    }
    r = call(client, "patch", "/loyalty/settings", staff, body)
    assert r.status_code == 200, r.json()


def give(tenant, email, points):
    with tenant_context(tenant.tenant):
        buyer = User.objects.get(email=email, principal_type="customer")
        loyalty.adjust(staff_user(tenant), buyer, points, "Starting points")
        return buyer


def balance(tenant, email="buyer@example.com") -> int:
    with tenant_context(tenant.tenant):
        return LoyaltyAccount.objects.get(customer__email=email).balance


def lots_match(tenant, email="buyer@example.com") -> bool:
    with tenant_context(tenant.tenant):
        acc = LoyaltyAccount.objects.get(customer__email=email)
        lots = PointsEntry.objects.filter(account=acc, status="posted", points__gt=0)
        return acc.balance == sum(lot.remaining for lot in lots)


def use_points(client, token, use=True):
    return store(client, "put", "/cart/points", token, {"use": use})


def test_points_quote_apply_and_place_order(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    staff = shop["staff"]
    setup(client, staff, tenant_a, make_plan)
    token = customer(client, make_customer, tenant_a)
    give(tenant_a, "buyer@example.com", 300)
    add(client, token, shop["variant"], 2)  # 500 + 50 shipping

    cart = store(client, "get", "/cart", token).json()
    assert cart["points"] == {
        "available": 300,
        "usable": 250,  # 50% of 500
        "value": "250.00",
        "min_points": 100,
        "problem": "",
        "using": False,
    }
    assert cart["total"] == "550.00" and cart["points_discount"] == "0.00"

    r = use_points(client, token)
    assert r.status_code == 200, r.json()
    cart = r.json()
    assert cart["points"]["using"] is True
    assert (cart["discount_total"], cart["points_discount"], cart["total"]) == (
        "250.00",
        "250.00",
        "300.00",
    )
    assert sum(Decimal(ln["points_discount"]) for ln in cart["lines"]) == Decimal("250.00")

    r = checkout(client, token)
    assert r.status_code == 201, r.json()
    order = r.json()["order"]
    assert (order["points_redeemed"], order["points_discount"], order["total"]) == (
        250,
        "250.00",
        "300.00",
    )
    assert balance(tenant_a) == 50 and lots_match(tenant_a)
    with tenant_context(tenant_a.tenant):
        o = Order.objects.get(pk=order["id"])
        assert sum(ln.points_discount for ln in o.lines.all()) == Decimal("250.00")
        assert o.payments.get().amount == Decimal("300.00")  # COD collects the rest
        spent = PointsEntry.objects.get(order=o, kind="redeem")
        assert spent.points == -250 and spent.note == f"Order {o.number}"
    # The cart's choice is cleared with the order.
    with tenant_context(tenant_a.tenant):
        from apps.orders.models import Cart

        assert Cart.objects.get(customer__email="buyer@example.com").use_points is False

    # Earned on what was paid for items (500 - 250), not on the points or shipping.
    deliver(client, staff, order["id"])
    with tenant_context(tenant_a.tenant):
        assert PointsEntry.objects.get(order_id=order["id"], kind="earn").points == 2


def test_gst_is_on_what_is_paid_after_points(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    staff = shop["staff"]
    setup(client, staff, tenant_a, make_plan)
    enable_gst(client, staff)
    set_rate(client, staff, shop["product"], "12")
    token = customer(client, make_customer, tenant_a)
    give(tenant_a, "buyer@example.com", 300)
    add(client, token, shop["variant"], 2)  # 500 + 50 shipping
    use_points(client, token)
    order = checkout(client, token).json()["order"]
    ln = order["lines"][0]
    # 250 paid for items, tax-inclusive at 12%: 223.21 taxable + 26.79 GST.
    assert ln["taxable_value"] == "223.21"
    assert Decimal(ln["cgst"]) + Decimal(ln["sgst"]) == Decimal("26.79")
    assert order["total"] == "300.00"


def test_points_need_the_minimum_and_a_signed_in_customer(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    staff = shop["staff"]
    setup(client, staff, tenant_a, make_plan, min_redeem_points=200)
    token = customer(client, make_customer, tenant_a)
    give(tenant_a, "buyer@example.com", 150)
    add(client, token, shop["variant"], 1)
    q = store(client, "get", "/cart", token).json()["points"]
    assert q["usable"] == 0 and q["problem"] == "You can use points once you have 200."
    r = use_points(client, token)
    assert r.status_code == 409 and "200" in r.json()["detail"]

    # Enough points, but the order is too small for the minimum (50% of 250 = 125 < 200).
    give(tenant_a, "buyer@example.com", 100)
    q = store(client, "get", "/cart", token).json()["points"]
    assert q["usable"] == 0 and q["problem"] == "This order is too small to use 200 points."

    # Guests have no points.
    store(client, "post", "/cart/lines", None, {"variant": shop["variant"], "quantity": 1})
    assert store(client, "get", "/cart").json()["points"] is None
    assert use_points(client, None).status_code == 403


def test_coupons_first_and_at_least_one_rupee_left(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    staff = shop["staff"]
    setup(client, staff, tenant_a, make_plan, max_redeem_percent=100)
    call(client, "patch", "/settings/checkout", staff, {"free_shipping_threshold": "100"})
    r = call(
        client,
        "post",
        "/marketing/coupons",
        staff,
        {"code": "TENOFF", "name": "Ten off", "kind": "percentage", "value": "10"},
    )
    assert r.status_code == 201, r.json()
    token = customer(client, make_customer, tenant_a)
    give(tenant_a, "buyer@example.com", 1000)
    add(client, token, shop["variant"], 2)
    assert store(client, "post", "/cart/coupon", token, {"code": "TENOFF"}).status_code == 200
    cart = use_points(client, token).json()
    # 500 - 50 coupon = 450 of items, free shipping: points pay 449, 1.00 is left to pay.
    assert (cart["discount_total"], cart["points_discount"], cart["total"]) == (
        "499.00",
        "449.00",
        "1.00",
    )
    r = checkout(client, token)
    assert r.status_code == 201, r.json()
    assert r.json()["order"]["points_redeemed"] == 449 and balance(tenant_a) == 551


def test_cancel_and_refunds_give_points_back_once(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    staff = shop["staff"]
    setup(client, staff, tenant_a, make_plan)
    token = customer(client, make_customer, tenant_a)
    give(tenant_a, "buyer@example.com", 300)

    # Cancelled before delivery: all 250 points come back, once.
    add(client, token, shop["variant"], 2)
    use_points(client, token)
    oid = checkout(client, token).json()["order"]["id"]
    assert balance(tenant_a) == 50
    r = call(client, "post", f"/orders/{oid}/cancel", staff, {"reason": "Out of stock"})
    assert r.status_code == 200, r.json()
    assert balance(tenant_a) == 300 and lots_match(tenant_a)
    with tenant_context(tenant_a.tenant):
        back = PointsEntry.objects.get(order_id=oid, kind="restore")
        assert back.points == 250 and back.expires_at is not None

    # Delivered, then half of what was paid is refunded: half the points come back.
    add(client, token, shop["variant"], 2)
    use_points(client, token)
    oid = checkout(client, token).json()["order"]["id"]
    deliver(client, staff, oid)  # collects 300 cash
    assert balance(tenant_a) == 50
    r = call(client, "post", f"/orders/{oid}/refund", staff, {"amount": "150", "reason": "Chipped"})
    assert r.status_code == 200, r.json()
    assert balance(tenant_a) == 175  # 50 + 125
    r = call(client, "post", f"/orders/{oid}/refund", staff, {"amount": "150", "reason": "Return"})
    assert r.status_code == 200, r.json()
    assert balance(tenant_a) == 300 and lots_match(tenant_a)
    with tenant_context(tenant_a.tenant):
        assert (
            sum(e.points for e in PointsEntry.objects.filter(order_id=oid, kind="restore")) == 250
        )


def test_points_changed_between_cart_and_checkout(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    staff = shop["staff"]
    setup(client, staff, tenant_a, make_plan)
    token = customer(client, make_customer, tenant_a)
    buyer = give(tenant_a, "buyer@example.com", 300)
    add(client, token, shop["variant"], 2)
    use_points(client, token)
    with tenant_context(tenant_a.tenant):  # spent elsewhere in the meantime
        loyalty.adjust(staff_user(tenant_a), buyer, -280, "Used in shop")
    # The cart is priced again at checkout: 20 points are below the minimum, so none are used.
    r = checkout(client, token)
    assert r.status_code == 201 and r.json()["order"]["points_redeemed"] == 0
    assert r.json()["order"]["total"] == "550.00" and balance(tenant_a) == 20


def test_marketplace_sellers_are_paid_before_points(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    staff = shop["staff"]
    setup(client, staff, tenant_a, make_plan, modules=("multivendor", "loyalty"))
    call(client, "patch", "/marketplace/settings", staff, {"enabled": True})
    seller = onboard(client, staff, tenant_a)
    p = seller_product(client, seller["token"])
    call(client, "post", f"/marketplace/product-approvals/{p['id']}/approve", staff)
    token = customer(client, make_customer, tenant_a)
    give(tenant_a, "buyer@example.com", 500)
    add(client, token, p["variants"][0]["id"], 1)  # 1000
    assert use_points(client, token).json()["points_discount"] == "500.00"
    r = checkout(client, token)
    assert r.status_code == 201, r.json()
    so = call(client, "get", "/marketplace/seller-orders", staff).json()["results"][0]
    # The seller's sale, commission and earning ignore the points (the store's cost).
    assert (so["subtotal"], so["commission_total"], so["earning_total"]) == (
        "1000.00",
        "100.00",
        "900.00",
    )


@pytest.mark.django_db(transaction=True)
def test_two_orders_cannot_spend_the_same_points(tenant_a, make_customer, make_plan) -> None:
    make_customer(tenant_a, "race@example.com")
    enable(tenant_a, make_plan, modules=("loyalty",), name="points")
    with tenant_context(tenant_a.tenant):
        buyer = User.objects.get(email="race@example.com", principal_type="customer")
        loyalty.adjust(staff_user(tenant_a), buyer, 300, "Start")
        orders = [
            Order.objects.create(
                number=f"ORD-RACE-{i}",
                email="race@example.com",
                customer=buyer,
                status=Order.Status.PENDING_PAYMENT,
                payment_method="cod",
                payment_status="unpaid",
                subtotal=Decimal("400"),
                discount_total=Decimal("200"),
                points_redeemed=200,
                points_discount=Decimal("200"),
                total=Decimal("200"),
                shipping_address={},
                billing_address={},
            )
            for i in range(3)
        ]
    results: list[str] = []
    barrier = threading.Barrier(3)

    def spend(order):
        try:
            with tenant_context(tenant_a.tenant):
                barrier.wait()
                loyalty.redeem(order, buyer, 200)
                results.append("ok")
        except loyalty.LoyaltyError as exc:
            results.append(exc.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=spend, args=(o,)) for o in orders]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["ok", "points_changed", "points_changed"]
    assert balance(tenant_a, "race@example.com") == 100
    assert lots_match(tenant_a, "race@example.com")
