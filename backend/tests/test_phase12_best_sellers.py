"""Phase 12 step 10: the best-sellers sort behind the "Best sellers" section (web and app)."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.orders.models import Order
from core.tenant_context import tenant_context

from .test_phase5_catalog import call, make_product
from .test_phase8_orders import add, checkout, customer, shop, store  # noqa: F401

pytestmark = pytest.mark.django_db


def best(client, slug="alpha") -> list[str]:
    r = store(client, "get", "/catalog/products?sort=best_selling", slug=slug)
    assert r.status_code == 200, r.json()
    return [p["name"] for p in r.json()["results"]]


def test_best_sellers_rank_units_sold_in_orders_that_went_ahead(
    client, shop, tenant_a, tenant_b, make_customer
) -> None:
    staff, loc = shop["staff"], shop["location"]["id"]
    variants = {"Mug": shop["variant"]}
    for name in ("Bowl", "Jar", "Vase"):
        p = make_product(
            client, staff, name=name, status="active", variants=[{"sku": name, "price": "99"}]
        )
        variants[name] = p["variants"][0]["id"]
        call(
            client,
            "post",
            "/inventory/stock/adjust",
            staff,
            {"variant": variants[name], "location": loc, "quantity_change": 9, "reason": "found"},
        )
    assert best(client) == []  # nothing sold yet

    buyer = customer(client, make_customer, tenant_a)

    def order(lines: dict[str, int]) -> dict:
        for name, qty in lines.items():
            add(client, buyer, variants[name], qty)
        r = checkout(client, buyer)
        assert r.status_code == 201, r.json()
        return r.json()["order"]

    order({"Mug": 1, "Bowl": 2})
    order({"Bowl": 1})
    cancelled = order({"Jar": 5})
    r = call(client, "post", f"/orders/{cancelled['id']}/cancel", staff, {"reason": "Test"})
    assert r.status_code == 200, r.json()
    old = order({"Vase": 4})
    with tenant_context(tenant_a.tenant):
        Order.objects.filter(pk=old["id"]).update(created_at=timezone.now() - timedelta(days=91))

    # Bowl (3) before Mug (1); the cancelled Jar and last quarter's Vase are left out.
    assert best(client) == ["Bowl", "Mug"]
    # Other stores only see their own sales.
    assert best(client, slug="bravo") == []
