"""Phase 10: sales analytics and CSV reports."""

# ruff: noqa: F811  (the ``shop`` fixture is imported from the Phase 8 tests)
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from apps.orders.models import Order
from core.tenant_context import tenant_context

from .test_phase5_catalog import call, make_product
from .test_phase8_orders import add, checkout, customer, shop, store  # noqa: F401
from .test_phase10_pos import enable_pos, sale

pytestmark = pytest.mark.django_db
IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def sales(client, shop, tenant_a, make_customer, make_plan):
    """Two online COD orders (one with a coupon), one cancelled, one POS sale."""
    staff = shop["staff"]
    call(
        client,
        "post",
        "/marketing/coupons",
        staff,
        {"name": "Fifty", "code": "FIFTY", "kind": "fixed", "value": "50"},
    )
    a = customer(client, make_customer, tenant_a, email="a@example.com")
    add(client, a, shop["variant"], 2)  # 500 + 50 shipping
    first = checkout(client, a).json()["order"]
    add(client, a, shop["variant"], 1)  # 250 - 50 + 50
    store(client, "post", "/cart/coupon", a, {"code": "FIFTY"})
    second = checkout(client, a).json()["order"]
    b = customer(client, make_customer, tenant_a, email="b@example.com")
    add(client, b, shop["variant"], 1)
    cancelled = checkout(client, b).json()["order"]
    store(client, "post", f"/account/orders/{cancelled['number']}/cancel", b, {})

    enable_pos(tenant_a, make_plan)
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
            "quantity_change": 2,
            "reason": "found",
        },
    )
    pos = sale(client, staff, loc, shop["variant"], 1, payment_method="upi").json()
    return {"staff": staff, "first": first, "second": second, "pos": pos}


def report(client, staff, **params):
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    r = call(client, "get", f"/analytics/sales?{qs}", staff)
    assert r.status_code == 200, r.json()
    return r.json()


def test_totals_match_the_orders(client, sales) -> None:
    today = timezone.now().astimezone(IST).date()
    data = report(client, sales["staff"], **{"from": today - timedelta(days=6), "to": today})
    s = data["summary"]
    # 550 (online) + 250 (online, -50 coupon, +50 shipping) + 250 (POS); the cancelled order is out.
    assert (s["orders"], s["units"], s["gross"], s["discounts"], s["shipping"], s["net"]) == (
        3,
        4,
        "1000.00",
        "50.00",
        "100.00",
        "1050.00",
    )
    assert s["average_order_value"] == "350.00"
    assert (s["customers_new"], s["customers_returning"], s["guest_or_walk_in_orders"]) == (1, 0, 1)
    assert len(data["series"]) == 7 and data["series"][-1]["net"] == "1050.00"
    assert all(p["orders"] == 0 for p in data["series"][:-1])  # zero-filled days
    assert {c["channel"]: c["net"] for c in data["channels"]} == {
        "online": "800.00",
        "pos": "250.00",
    }
    assert {p["payment_method"]: p["orders"] for p in data["payment_methods"]} == {
        "cod": 2,
        "upi": 1,
    }
    assert data["top_products"] == [{"product_name": "Mug", "units": 4, "sales": "950.00"}]
    assert data["coupons"] == [
        {"name": "FIFTY", "orders": 1, "discount": "50.00", "sales": "250.00"}
    ]
    assert data["timezone"] == "Asia/Kolkata"


def test_days_follow_the_store_timezone(client, sales, tenant_a) -> None:
    # 20:00 UTC on 1 Mar is 01:30 IST on 2 Mar (fixed past dates: no other orders there).
    late = datetime(2025, 3, 1, 20, 0, tzinfo=ZoneInfo("UTC"))
    with tenant_context(tenant_a.tenant):
        Order.objects.filter(number=sales["first"]["number"]).update(created_at=late)
    one_day = report(client, sales["staff"], **{"from": "2025-03-02", "to": "2025-03-02"})
    assert one_day["summary"]["orders"] == 1
    assert (
        report(client, sales["staff"], **{"from": "2025-03-01", "to": "2025-03-01"})["summary"][
            "orders"
        ]
        == 0
    )
    monthly = report(
        client, sales["staff"], **{"from": "2025-02-15", "to": "2025-03-31", "interval": "month"}
    )
    assert [p["period"] for p in monthly["series"]] == ["2025-02-01", "2025-03-01"]


def test_validation_permissions_and_csv(client, sales, tenant_a, make_customer) -> None:
    staff = sales["staff"]
    bad = call(client, "get", "/analytics/sales?from=2026-12-10&to=2026-12-01", staff)
    assert bad.status_code == 400 and "from" in bad.json()["fields"]
    assert (
        call(client, "get", "/analytics/sales?from=2024-01-01&to=2026-12-01", staff).status_code
        == 400
    )
    assert call(client, "get", "/analytics/sales?interval=hour", staff).status_code == 400
    shopper = customer(client, make_customer, tenant_a, email="c@example.com")
    assert call(client, "get", "/analytics/sales", shopper).status_code in (401, 403)

    # CSV export, with spreadsheet-formula injection neutralised.
    evil = make_product(
        client,
        staff,
        name="=HYPERLINK(1)",
        status="active",
        variants=[{"sku": "EV", "price": "10"}],
    )
    with tenant_context(tenant_a.tenant):
        from apps.orders.models import OrderLine

        OrderLine.objects.filter(order__number=sales["first"]["number"]).update(
            product_name=evil["name"]
        )
    r = call(client, "get", "/analytics/export?report=products", staff)
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.content.decode())))
    assert rows[0] == ["product", "units", "sales"]
    assert ["'=HYPERLINK(1)", "2", "500.00"] in rows
    orders = list(
        csv.reader(
            io.StringIO(
                call(client, "get", "/analytics/export?report=orders", staff).content.decode()
            )
        )
    )
    assert len(orders) == 4 and {o[2] for o in orders[1:]} == {"online", "pos"}
    assert call(client, "get", "/analytics/export?report=secret", staff).status_code == 400
