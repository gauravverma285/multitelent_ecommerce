"""Phase 10: point of sale (module ``pos``)."""

# ruff: noqa: F811  (the ``shop`` fixture is imported from the Phase 8 tests)

from __future__ import annotations

import pytest

from apps.orders.models import Order
from apps.payments.models import Payment
from core.tenant_context import tenant_context

from .test_phase5_catalog import call, make_product
from .test_phase8_orders import customer, on_hand, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def enable_pos(tenant, make_plan, *, shifts=False):
    """Turn POS on. ``shifts``: whether sales need an open till shift (Phase 12). Tests written
    before shifts existed sell without them."""
    from apps.modules.services import set_module_enabled
    from apps.pos.models import PosSettings
    from apps.subscriptions.services import assign_plan

    assign_plan(tenant.tenant, make_plan("pos-plan", modules=("pos",)))
    with tenant_context(tenant.tenant):
        set_module_enabled("pos", True)
        PosSettings.objects.update_or_create(defaults={"require_shift": shifts})


@pytest.fixture
def till(client, shop, tenant_a, make_plan):
    enable_pos(tenant_a, make_plan)
    staff = shop["staff"]
    store_loc = call(
        client,
        "post",
        "/inventory/locations",
        staff,
        {"name": "MG Road shop", "type": "store", "city": "Bengaluru"},
    ).json()
    r = call(
        client,
        "post",
        "/inventory/stock/adjust",
        staff,
        {
            "variant": shop["variant"],
            "location": store_loc["id"],
            "quantity_change": 3,
            "reason": "found",
        },
    )
    assert r.status_code == 201, r.json()
    return {**shop, "shop_loc": store_loc}


def sale(client, staff, loc, variant, qty=1, **extra):
    return call(
        client,
        "post",
        "/pos/sales",
        staff,
        {
            "location": loc["id"],
            "lines": [{"variant": variant, "quantity": qty}],
            "payment_method": "cash",
            **extra,
        },
    )


def test_pos_is_off_until_enabled(client, shop) -> None:
    assert call(client, "get", "/pos/context", shop["staff"]).status_code == 404
    assert call(client, "post", "/pos/sales", shop["staff"], {}).status_code == 404


def test_cash_sale_takes_stock_from_the_shop(client, till, tenant_a) -> None:
    staff, loc = till["staff"], till["shop_loc"]
    ctx = call(client, "get", "/pos/context", staff).json()
    assert [x["name"] for x in ctx["locations"]] == ["MG Road shop"]  # store locations only
    found = call(client, "get", f"/pos/lookup?q=mug&location={loc['id']}", staff).json()
    assert found[0]["sku"] == "MUG" and found[0]["available"] == 3 and found[0]["exact"] is True

    quote = call(
        client,
        "post",
        "/pos/quote",
        staff,
        {"location": loc["id"], "lines": [{"variant": till["variant"], "quantity": 2}]},
    ).json()
    assert (quote["subtotal"], quote["total"]) == ("500.00", "500.00")

    warehouse_before = on_hand(tenant_a, till["variant"]) - 3
    short = sale(client, staff, loc, till["variant"], 2, cash_tendered="400")
    assert short.status_code == 400 and "cash_tendered" in short.json()["fields"]
    r = sale(client, staff, loc, till["variant"], 2, cash_tendered="1000")
    assert r.status_code == 201, r.json()
    body = r.json()
    assert (body["total"], body["change_due"], body["location"]) == (
        "500.00",
        "500.00",
        "MG Road shop",
    )

    with tenant_context(tenant_a.tenant):
        from apps.inventory.models import StockLevel

        o = Order.objects.get(pk=body["id"])
        assert (o.channel, o.status, o.payment_status) == ("pos", "delivered", "paid")
        assert o.payments.get().method == Payment.Method.CASH
        shop_qty = StockLevel.objects.get(variant_id=till["variant"], location_id=loc["id"]).on_hand
    assert shop_qty == 1  # 3 - 2 at the shop
    assert on_hand(tenant_a, till["variant"]) - shop_qty == warehouse_before  # warehouse untouched

    # Not enough at the shop: nothing is created.
    over = sale(client, staff, loc, till["variant"], 2)
    assert over.status_code == 409 and over.json()["code"] == "out_of_stock"
    assert len(call(client, "get", "/pos/recent", staff).json()) == 1

    pdf = call(client, "get", f"/pos/sales/{body['id']}/receipt?change=500", staff)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    listed = call(client, "get", "/orders?channel=pos", staff).json()["results"]
    assert [x["number"] for x in listed] == [body["number"]] and listed[0]["channel"] == "pos"
    assert call(client, "get", "/orders?channel=online", staff).json()["count"] == 0


def test_upi_sale_with_customer_and_coupon(client, till, tenant_a, make_customer) -> None:
    staff, loc = till["staff"], till["shop_loc"]
    call(
        client,
        "post",
        "/marketing/coupons",
        staff,
        {"name": "Ten", "code": "TEN", "kind": "percentage", "value": "10"},
    )
    make_customer(tenant_a, "walkin@example.com")
    unknown = sale(client, staff, loc, till["variant"], customer_email="ghost@example.com")
    assert unknown.status_code == 400 and "customer_email" in unknown.json()["fields"]
    bad_code = sale(client, staff, loc, till["variant"], coupon_code="NOPE")
    assert bad_code.json()["fields"] == {"coupon_code": ["This code is not valid."]}
    r = sale(
        client,
        staff,
        loc,
        till["variant"],
        payment_method="upi",
        payment_reference="UPI-123<script>",
        customer_email="WALKIN@example.com",
        coupon_code="ten",
    )
    assert r.status_code == 201, r.json()
    assert r.json()["total"] == "225.00"
    detail = call(client, "get", f"/orders/{r.json()['id']}", staff).json()
    assert detail["email"] == "walkin@example.com" and detail["coupon_code"] == "TEN"
    assert any("ref UPI-123script" in e["message"] for e in detail["events"])  # sanitised


def test_pos_refuses_seller_products_and_customers(client, till, tenant_a, make_customer) -> None:
    staff, loc = till["staff"], till["shop_loc"]
    bundle = make_product(
        client,
        staff,
        name="Kit",
        type="bundle",
        status="active",
        bundle_items=[{"variant": till["variant"], "quantity": 2}],
        variants=[{"sku": "KIT", "price": "400"}],
    )
    r = sale(client, staff, loc, bundle["variants"][0]["id"])
    assert r.status_code == 400 and r.json()["fields"] == {
        "lines": ["Bundles are not sold at the till."]
    }
    token = customer(client, make_customer, tenant_a)
    assert call(client, "get", "/pos/context", token).status_code in (401, 403)
