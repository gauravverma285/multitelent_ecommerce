"""Phase 10 performance: SQL query budgets on hot endpoints.

Each list endpoint must use the same number of queries for 2 items as for 8 (no N+1), and stay
under a fixed budget. A failure here means a change added per-row queries."""

# ruff: noqa: F811  (the ``shop`` fixture is imported from the Phase 8 tests)
from __future__ import annotations

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from .test_phase5_catalog import call, make_product
from .test_phase8_orders import add, checkout, customer, shop, store  # noqa: F401

pytestmark = pytest.mark.django_db


def count(fn) -> int:
    fn()  # warm per-tenant caches (settings, modules) so only the request's own queries count
    with CaptureQueriesContext(connection) as ctx:
        r = fn()
    assert r.status_code == 200, getattr(r, "content", b"")[:300]
    if __import__("os").environ.get("QDUMP"):
        from collections import Counter

        for sql, n in Counter(q["sql"][:160] for q in ctx.captured_queries).most_common(6):
            print(n, sql)
    return len(ctx.captured_queries)


def products(client, staff, n, start=0):
    for i in range(start, start + n):
        make_product(
            client,
            staff,
            name=f"Item {i}",
            status="active",
            variants=[{"sku": f"IT-{i}", "price": "100"}],
        )


def test_storefront_catalog_has_no_n_plus_one(client, shop) -> None:
    staff = shop["staff"]
    products(client, staff, 2)
    few = count(lambda: store(client, "get", "/catalog/products", None))
    products(client, staff, 6, start=2)
    many = count(lambda: store(client, "get", "/catalog/products", None))
    print("catalog list queries", few, many)
    assert many == few
    assert many <= 20  # measured 17
    detail = count(
        lambda: store(client, "get", f"/catalog/products/{shop['product']['slug']}", None)
    )
    print("product detail queries", detail)
    assert detail <= 22  # measured 19


def test_cart_and_order_lists_have_no_n_plus_one(client, shop, tenant_a, make_customer) -> None:
    staff, loc = shop["staff"], shop["location"]
    token = customer(client, make_customer, tenant_a)
    extra = []
    for i in range(6):
        p = make_product(
            client,
            staff,
            name=f"Thing {i}",
            status="active",
            variants=[{"sku": f"TH-{i}", "price": "10"}],
        )
        call(
            client,
            "post",
            "/inventory/stock/adjust",
            staff,
            {
                "variant": p["variants"][0]["id"],
                "location": loc["id"],
                "quantity_change": 50,
                "reason": "found",
            },
        )
        extra.append(p["variants"][0]["id"])
    add(client, token, extra[0])
    add(client, token, extra[1])
    few = count(lambda: store(client, "get", "/cart", token))
    for v in extra[2:]:
        add(client, token, v)
    many = count(lambda: store(client, "get", "/cart", token))
    print("cart queries", few, many)
    assert many == few and many <= 26  # measured 23

    checkout(client, token)
    one = count(lambda: call(client, "get", "/orders", staff))
    for v in extra[:3]:
        add(client, token, v)
        checkout(client, token)
    four = count(lambda: call(client, "get", "/orders", staff))
    print("admin order list queries", one, four)
    assert four == one and four <= 16  # measured 13
    mine = count(lambda: store(client, "get", "/account/orders", token))
    print("customer order list queries", mine)
    assert mine <= 16  # measured 13
