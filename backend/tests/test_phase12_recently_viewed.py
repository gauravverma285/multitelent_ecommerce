"""Phase 12 step 9: recently viewed products for signed-in customers."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import pytest

from apps.catalog.models import Product
from apps.customers import services
from apps.customers.models import RecentlyViewed
from core.tenant_context import tenant_context

from .test_phase5_catalog import make_product
from .test_phase8_orders import customer, shop, store  # noqa: F401

pytestmark = pytest.mark.django_db
RV = "/account/recently-viewed"


def names(r) -> list[str]:
    assert r.status_code == 200, r.json()
    return [i["product"]["name"] for i in r.json()]


def test_views_are_recorded_newest_first_capped_and_cleared(
    client, shop, tenant_a, make_customer, monkeypatch
) -> None:
    staff = shop["staff"]
    ids = {"Mug": shop["product"]["id"]}
    for name in ("Bowl", "Cup", "Jar"):
        p = make_product(
            client, staff, name=name, status="active", variants=[{"sku": name, "price": "99"}]
        )
        ids[name] = p["id"]
    draft = make_product(client, staff, name="Secret", variants=[{"sku": "SEC", "price": "1"}])

    assert store(client, "get", RV, None).status_code == 401
    asha = customer(client, make_customer, tenant_a)
    assert names(store(client, "get", RV, asha)) == []

    # One view at a time, as the product page sends them.
    for name in ("Mug", "Bowl"):
        r = store(client, "post", RV, asha, {"products": [ids[name]]})
    assert names(r) == ["Bowl", "Mug"]
    assert r.json()[0]["product"]["slug"] == "bowl"

    # A guest's list merged on sign-in (newest first); repeats move up, drafts are skipped.
    r = store(
        client, "post", RV, asha, {"products": [ids["Cup"], draft["id"], ids["Mug"], ids["Cup"]]}
    )
    assert names(r) == ["Cup", "Mug", "Bowl"]

    # Products that go offline drop out of the list.
    with tenant_context(tenant_a.tenant):
        Product.objects.filter(pk=ids["Bowl"]).update(status="draft")
    assert names(store(client, "get", RV, asha)) == ["Cup", "Mug"]

    # Only the newest are kept.
    monkeypatch.setattr(services, "MAX_RECENT", 3)
    store(client, "post", RV, asha, {"products": [ids["Jar"]]})
    with tenant_context(tenant_a.tenant):
        assert RecentlyViewed.objects.count() == 3

    bad = store(client, "post", RV, asha, {"products": ["nope"]})
    assert bad.status_code == 400
    too_many = store(client, "post", RV, asha, {"products": [ids["Mug"]] * 21})
    assert too_many.status_code == 400

    # Each customer has their own list.
    ravi = customer(client, make_customer, tenant_a, email="ravi@example.com")
    assert names(store(client, "get", RV, ravi)) == []

    assert store(client, "delete", RV, asha).status_code == 204
    assert names(store(client, "get", RV, asha)) == []


def test_other_stores_products_are_never_recorded(
    client, shop, tenant_a, tenant_b, make_customer
) -> None:
    mug = shop["product"]["id"]
    other = customer(client, make_customer, tenant_b, slug="bravo")
    r = store(client, "post", RV, other, {"products": [mug]}, slug="bravo")
    assert names(r) == []
    with tenant_context(tenant_b.tenant):
        assert RecentlyViewed.objects.count() == 0
    asha = customer(client, make_customer, tenant_a)
    store(client, "post", RV, asha, {"products": [mug]})
    with tenant_context(tenant_a.tenant):
        assert RecentlyViewed.objects.count() == 1
