"""Phase 12 (6/10): point of sale shifts, cash in/out, refunds at the till and receipts."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import pytest

from apps.orders.models import Order
from core.tenant_context import tenant_context

from .test_phase5_catalog import call
from .test_phase8_orders import add, checkout, customer, on_hand, shop  # noqa: F401
from .test_phase10_pos import enable_pos, sale

pytestmark = pytest.mark.django_db


@pytest.fixture
def till(client, shop, tenant_a, make_plan):
    """POS on, a shop with 10 mugs (250 each). Shifts are required (new set-up default)."""
    enable_pos(tenant_a, make_plan, shifts=True)
    staff = shop["staff"]
    loc = call(
        client, "post", "/inventory/locations", staff, {"name": "Shop", "type": "store"}
    ).json()
    call(
        client,
        "post",
        "/inventory/stock/adjust",
        staff,
        {
            "variant": shop["variant"],
            "location": loc["id"],
            "quantity_change": 10,
            "reason": "found",
        },
    )
    return {**shop, "shop_loc": loc}


def open_shift(client, till, register="Till 1", opening="1000"):
    r = call(
        client,
        "post",
        "/pos/shifts",
        till["staff"],
        {"location": till["shop_loc"]["id"], "register": register, "opening_float": opening},
    )
    return r


def test_shift_totals_variance_and_one_open_shift_per_register(client, till) -> None:
    staff, loc, mug = till["staff"], till["shop_loc"], till["variant"]
    ctx = call(client, "get", "/pos/context", staff).json()
    assert ctx["require_shift"] is True and ctx["open_shifts"] == []
    no_shift = sale(client, staff, loc, mug)
    assert no_shift.status_code == 409 and no_shift.json()["code"] == "shift_required"

    s = open_shift(client, till)
    assert s.status_code == 201, s.json()
    shift = s.json()
    again = open_shift(client, till)
    assert again.status_code == 409 and again.json()["code"] == "shift_open"
    assert open_shift(client, till, register="Till 2").status_code == 201  # another register

    sid = shift["id"]
    assert sale(client, staff, loc, mug, 2, shift=sid, cash_tendered="500").status_code == 201
    assert sale(client, staff, loc, mug, 1, shift=sid, payment_method="upi").status_code == 201
    assert sale(client, staff, loc, mug, 1, shift=sid, payment_method="card").status_code == 201
    out = {"kind": "out", "amount": "300", "reason": "bank_deposit", "note": "Deposit slip 12"}
    assert call(client, "post", f"/pos/shifts/{sid}/cash", staff, out).status_code == 201
    cin = {"kind": "in", "amount": "100", "reason": "float_top_up"}
    assert call(client, "post", f"/pos/shifts/{sid}/cash", staff, cin).status_code == 201
    too_much = {"kind": "out", "amount": "99999", "reason": "petty_cash"}
    assert call(client, "post", f"/pos/shifts/{sid}/cash", staff, too_much).status_code == 400

    rep = call(client, "get", f"/pos/shifts/{sid}", staff).json()["report"]
    assert rep["sale_count"] == 3
    assert {t["method"]: t["sales"] for t in rep["tenders"]} == {
        "cash": "500.00",
        "upi": "250.00",
        "card": "250.00",
    }
    # 1000 float + 500 cash sales - 300 out + 100 in
    assert rep["expected_cash"] == "1300.00" and rep["variance"] is None

    closed = call(client, "post", f"/pos/shifts/{sid}/close", staff, {"counted_cash": "1290"})
    assert closed.status_code == 200, closed.json()
    c = closed.json()
    assert c["status"] == "closed" and c["expected_cash"] == "1300.00"
    assert c["report"]["variance"] == "-10.00"
    assert sale(client, staff, loc, mug, shift=sid).json()["code"] == "shift_closed"
    assert open_shift(client, till).status_code == 201  # the register can open again


def test_refund_at_the_till_reduces_expected_cash(client, till, tenant_a) -> None:
    staff, loc, mug = till["staff"], till["shop_loc"], till["variant"]
    sid = open_shift(client, till, opening="200").json()["id"]
    sold = sale(client, staff, loc, mug, 3, shift=sid).json()
    with tenant_context(tenant_a.tenant):
        invoice = Order.objects.get(pk=sold["id"]).invoice_number
    found = call(client, "get", f"/pos/till/find?q={invoice or sold['number']}", staff).json()
    assert found["number"] == sold["number"]
    line = found["lines"][0]
    assert line["refundable_quantity"] == 3

    before = on_hand(tenant_a, mug)
    # Cash comes out of a shift: refusing without one when shifts are required.
    r = call(client, "post", f"/pos/sales/{sold['id']}/refund", staff, {"lines": {line["id"]: 1}})
    assert r.status_code == 409 and r.json()["code"] == "shift_required"
    over = {"lines": {line["id"]: 4}, "shift": sid}
    assert call(client, "post", f"/pos/sales/{sold['id']}/refund", staff, over).status_code == 400
    r = call(
        client,
        "post",
        f"/pos/sales/{sold['id']}/refund",
        staff,
        {"lines": {line["id"]: 1}, "shift": sid, "restock": True, "reason": "damaged"},
    )
    assert r.status_code == 201, r.json()
    assert r.json()["refund_amount"] == "250.00"
    assert r.json()["sale"]["lines"][0]["refundable_quantity"] == 2
    assert on_hand(tenant_a, mug) == before + 1
    rep = call(client, "get", f"/pos/shifts/{sid}", staff).json()["report"]
    assert rep["cash_sales"] == "750.00" and rep["cash_refunds"] == "250.00"
    assert rep["expected_cash"] == "700.00"  # 200 + 750 - 250

    # Without restocking: stock stays as it is.
    before = on_hand(tenant_a, mug)
    r = call(
        client,
        "post",
        f"/pos/sales/{sold['id']}/refund",
        staff,
        {"lines": {line["id"]: 1}, "shift": sid, "restock": False},
    )
    assert r.status_code == 201 and on_hand(tenant_a, mug) == before

    receipt = call(client, "get", f"/pos/sales/{sold['id']}/receipt-data?change=0", staff).json()
    assert receipt["number"] == sold["number"] and receipt["register"] == "Till 1"
    assert receipt["refunded_total"] == "500.00"
    assert receipt["payments"][0]["label"] == "Cash (in store)"
    assert receipt["lines"][0]["quantity"] == 3
    # The QR code opens the sale's page by its private link, the same on every reprint.
    assert f"/order/{sold['number']}?key=" in receipt["order_url"]
    assert receipt["qr_svg"].startswith("<svg")
    again = call(client, "get", f"/pos/sales/{sold['id']}/receipt-data", staff).json()
    assert again["order_url"] == receipt["order_url"]
    key = receipt["order_url"].split("key=")[1]
    page = client.get(
        f"/api/v1/store/guest-orders/{sold['number']}?key={key}", HTTP_HOST="alpha.localhost"
    )
    assert page.status_code == 200, page.content


def test_existing_pos_stores_keep_selling_without_shifts(client, till, tenant_a) -> None:
    from apps.pos.models import PosSettings
    from apps.pos.shifts import settings_for_tenant

    staff = till["staff"]
    call(client, "patch", "/pos/settings", staff, {"require_shift": False})
    assert sale(client, staff, till["shop_loc"], till["variant"]).status_code == 201
    with tenant_context(tenant_a.tenant):
        # A store that sold through POS before shifts existed gets "off" on first use.
        PosSettings.objects.all().delete()
        assert settings_for_tenant().require_shift is False


def test_pos_module_off_hides_shifts_and_refunds(client, shop) -> None:
    staff = shop["staff"]
    for method, path in (
        ("get", "/pos/shifts"),
        ("post", "/pos/shifts"),
        ("get", "/pos/settings"),
        ("get", "/pos/till/find?q=ORD-0001"),
    ):
        assert call(client, method, path, staff, {}).status_code == 404
