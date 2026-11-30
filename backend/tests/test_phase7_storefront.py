"""Phase 7: customer addresses and wishlist, catalog-driven builder sections, sitemap feed."""

from __future__ import annotations

import pytest

from apps.builder.content import clean_page_content
from apps.customers.services import normalise_phone

from .conftest import bearer, host, login
from .test_phase4_builder import owner
from .test_phase5_catalog import call, get, make_product

pytestmark = pytest.mark.django_db
S = "/api/v1/store"


def customer_token(client, make_customer, created, email="shopper@example.com", slug="alpha"):
    make_customer(created, email)
    r = login(client, prefix=S, host_name=host(slug), email=email)
    assert r.status_code == 200, r.json()
    return r.json()["access_token"]


def store(client, method, path, token=None, data=None, slug="alpha"):
    kwargs = {"format": "json"} if method != "get" else {}
    auth = bearer(token) if token else {}
    return getattr(client, method)(
        f"{S}{path}", data if data is not None else {}, HTTP_HOST=host(slug), **kwargs, **auth
    )


ADDRESS = {
    "full_name": "Asha Rao",
    "phone": "+91 98765-43210",
    "line1": "12 MG Road",
    "city": "Bengaluru",
    "state": "karnataka",
    "postal_code": "560001",
}


@pytest.mark.parametrize(
    ("raw", "country", "expected"),
    [
        ("9876543210", "IN", "+919876543210"),
        ("+91 98765 43210", "IN", "+919876543210"),
        ("09876543210", "IN", "+919876543210"),
        ("919876543210", "IN", "+919876543210"),
        ("1234567890", "IN", None),  # Indian mobiles start with 6-9
        ("98765", "IN", None),
        ("+44 20 7946 0958", "GB", "+442079460958"),
        ("abc", "GB", None),
    ],
)
def test_phone_normalisation(raw, country, expected) -> None:
    assert normalise_phone(raw, country) == expected


def test_address_book(client, tenant_a, make_customer) -> None:
    token = customer_token(client, make_customer, tenant_a)
    assert store(client, "get", "/account/addresses").status_code in (401, 403)
    r = store(client, "post", "/account/addresses", token, ADDRESS)
    assert r.status_code == 201, r.json()
    first = r.json()
    assert first["state"] == "Karnataka" and first["phone"] == "+919876543210"
    assert first["is_default_shipping"] and first["is_default_billing"]  # first is the default

    bad = store(
        client,
        "post",
        "/account/addresses",
        token,
        {**ADDRESS, "postal_code": "012345", "state": "Atlantis", "phone": "123"},
    )
    assert bad.status_code == 400
    assert set(bad.json()["fields"]) == {"postal_code", "state", "phone"}
    abroad = store(
        client,
        "post",
        "/account/addresses",
        token,
        {
            **ADDRESS,
            "country": "GB",
            "state": "London",
            "postal_code": "SW1A 1AA",
            "phone": "+44 20 7946 0958",
        },
    )
    assert abroad.status_code == 201, abroad.json()
    assert abroad.json()["is_default_shipping"] is False

    # Making the second address the default moves the flag (one default per kind).
    r = store(
        client,
        "patch",
        f"/account/addresses/{abroad.json()['id']}",
        token,
        {"is_default_shipping": True},
    )
    assert r.status_code == 200 and r.json()["is_default_shipping"]
    listed = store(client, "get", "/account/addresses", token).json()
    assert [a["is_default_shipping"] for a in listed] == [True, False]
    # Deleting the default promotes another address.
    assert (
        store(client, "delete", f"/account/addresses/{abroad.json()['id']}", token).status_code
        == 204
    )
    assert store(client, "get", "/account/addresses", token).json()[0]["is_default_shipping"]

    states = store(client, "get", "/geo/indian-states").json()["states"]
    assert "Karnataka" in states and len(states) == 36


def test_addresses_are_private_to_each_customer_and_store(
    client, tenant_a, tenant_b, make_customer
) -> None:
    alice = customer_token(client, make_customer, tenant_a, "alice@example.com")
    bob = customer_token(client, make_customer, tenant_a, "bob@example.com")
    a = store(client, "post", "/account/addresses", alice, ADDRESS).json()
    assert store(client, "get", "/account/addresses", bob).json() == []
    assert (
        store(client, "patch", f"/account/addresses/{a['id']}", bob, {"city": "X"}).status_code
        == 404
    )
    assert store(client, "delete", f"/account/addresses/{a['id']}", bob).status_code == 404
    # Alice's token is not valid on another store.
    assert store(client, "get", "/account/addresses", alice, slug="bravo").status_code in (401, 403)
    # Staff tokens cannot use customer endpoints.
    assert store(client, "get", "/account/addresses", owner(client)).status_code in (401, 403)


def test_wishlist(client, tenant_a, make_customer) -> None:
    staff = owner(client)
    tee = make_product(client, staff, name="Tee", status="active")
    draft = make_product(client, staff, name="Secret")
    token = customer_token(client, make_customer, tenant_a)
    r = store(client, "post", "/account/wishlist", token, {"product": "tee"})
    assert r.status_code == 201, r.json()
    assert [i["product"]["slug"] for i in r.json()] == ["tee"]
    assert r.json()[0]["product"]["availability"] == "out_of_stock"
    again = store(client, "post", "/account/wishlist", token, {"product": tee["id"]})
    assert len(again.json()) == 1  # idempotent
    assert (
        store(client, "post", "/account/wishlist", token, {"product": "secret"}).status_code == 404
    )  # drafts are not public
    assert (
        store(client, "post", "/account/wishlist", token, {"product": draft["id"]}).status_code
        == 404
    )
    # Archived products drop out of the list.
    call(client, "post", "/catalog/products/bulk", staff, {"ids": [tee["id"]], "action": "archive"})
    assert store(client, "get", "/account/wishlist", token).json() == []
    call(
        client, "post", "/catalog/products/bulk", staff, {"ids": [tee["id"]], "action": "activate"}
    )
    assert len(store(client, "get", "/account/wishlist", token).json()) == 1
    assert store(client, "delete", f"/account/wishlist/{tee['id']}", token).status_code == 204
    assert store(client, "get", "/account/wishlist", token).json() == []


def test_hand_picked_products_keep_their_order_and_in_stock_filter(client, tenant_a) -> None:
    staff = owner(client)
    for name in ("Alpha", "Bravo", "Charlie"):
        make_product(
            client,
            staff,
            name=name,
            status="active",
            variants=[{"sku": name.upper(), "price": "10", "track_inventory": name != "Bravo"}],
        )
    names = [
        p["name"] for p in get(client, "/products", slugs="charlie,alpha,bravo").json()["results"]
    ]
    assert names == ["Charlie", "Alpha", "Bravo"]
    # Only Bravo is available (it does not track inventory); the others have no stock.
    assert [p["name"] for p in get(client, "/products", in_stock="true").json()["results"]] == [
        "Bravo"
    ]


def test_sitemap_lists_only_public_urls(client, tenant_a) -> None:
    staff = owner(client)
    cat = call(client, "post", "/catalog/categories", staff, {"name": "Mugs"}).json()
    hidden = call(
        client, "post", "/catalog/categories", staff, {"name": "Hidden", "is_active": False}
    ).json()
    make_product(client, staff, name="Cup", status="active", primary_category=cat["id"])
    make_product(client, staff, name="Draft Cup", primary_category=cat["id"])
    make_product(client, staff, name="Hidden Cup", status="active", primary_category=hidden["id"])
    paths = {e["path"] for e in store(client, "get", "/sitemap").json()["entries"]}
    assert {"/c/mugs", "/p/cup"} <= paths
    assert not {"/c/hidden", "/p/draft-cup", "/p/hidden-cup"} & paths


def test_catalog_sections_upgrade_from_v1() -> None:
    v1 = {
        "sections": [
            {
                "id": "s_f1",
                "type": "featured_products",
                "version": 1,
                "settings": {"heading": "Picks", "limit": 4, "columns": "4"},
            },
            {
                "id": "s_g1",
                "type": "category_grid",
                "version": 1,
                "settings": {"heading": "Shop", "items": [], "columns": "3"},
            },
            {
                "id": "s_c1",
                "type": "product_carousel",
                "version": 1,
                "settings": {"heading": "More", "source": "new_arrivals", "limit": 6},
            },
        ]
    }
    out = clean_page_content(v1)
    by = {s["type"]: s for s in out["sections"]}
    assert by["featured_products"]["version"] == 2
    assert by["featured_products"]["settings"]["category"] == ""
    assert by["category_grid"]["settings"]["source"] == "manual"  # v1 grids keep their items
    assert by["product_carousel"]["settings"]["source"] == "new_arrivals"
    assert clean_page_content(out) == out
