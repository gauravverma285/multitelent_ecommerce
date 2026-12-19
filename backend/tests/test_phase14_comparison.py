"""Phase 14 step 9: product comparison (``GET /api/v1/store/compare?ids=``)."""

from __future__ import annotations

import uuid

import pytest

from apps.catalog.models import Attribute, Product
from apps.orders.models import Review
from core.tenant_context import tenant_context

from .conftest import host
from .test_phase4_builder import owner
from .test_phase5_catalog import call, make_attr, make_cat, make_product
from .test_phase13_couriers import enable

pytestmark = pytest.mark.django_db


def compare(client, ids, slug="alpha"):
    return client.get(
        "/api/v1/store/compare", {"ids": ",".join(str(i) for i in ids)}, HTTP_HOST=host(slug)
    )


@pytest.fixture
def shelf(client, tenant_a, make_plan):
    """Kitchen (Material, Capacity) and Garden (Height) plus a global Warranty; four products."""
    token = owner(client)
    material = make_attr(client, token, name="Material", type="text")
    capacity = make_attr(client, token, name="Capacity", type="number")
    height = make_attr(client, token, name="Height", type="number")
    make_attr(client, token, name="Warranty", type="text", is_global=True)
    finish = make_attr(
        client,
        token,
        name="Finish",
        type="dropdown",
        options=[{"label": "Matte"}, {"label": "Gloss"}],
    )
    secret = make_attr(client, token, name="Supplier code", type="text", is_specification=False)
    with tenant_context(tenant_a.tenant):
        # The store's attribute order: Warranty, Height, Capacity, Finish, Material.
        for code, pos in (
            ("warranty", 1),
            ("height", 2),
            ("capacity", 3),
            ("finish", 4),
            ("material", 5),
        ):
            Attribute.objects.filter(code=code).update(position=pos)
    kitchen = make_cat(client, token, "Kitchen")
    garden = make_cat(client, token, "Garden")
    for cat, attrs in ((kitchen, [material, capacity, finish, secret]), (garden, [height])):
        r = call(
            client,
            "put",
            f"/catalog/categories/{cat['id']}/attributes",
            token,
            {"attributes": [a["id"] for a in attrs]},
        )
        assert r.status_code == 200, r.json()
    mug = make_product(
        client,
        token,
        name="Mug",
        status="active",
        primary_category=kitchen["id"],
        brand="Clayworks",
        attributes={
            "material": "Ceramic",
            "capacity": 350,
            "finish": "matte",
            secret["code"]: "X1",
        },
        variants=[{"sku": "MUG-1", "price": "250.00"}],
    )
    kettle = make_product(
        client,
        token,
        name="Kettle",
        status="active",
        primary_category=kitchen["id"],
        attributes={"material": "Steel", "capacity": 1500, "warranty": "1 year"},
        variants=[{"sku": "KET-1", "price": "1200.00", "compare_at_price": "1500.00"}],
    )
    pot = make_product(
        client,
        token,
        name="Pot",
        status="active",
        primary_category=garden["id"],
        attributes={"height": 30},
        variants=[{"sku": "POT-1", "price": "400.00"}],
    )
    draft = make_product(
        client,
        token,
        name="Draft",
        primary_category=kitchen["id"],
        variants=[{"sku": "DRF-1", "price": "10.00"}],
    )
    return {
        "token": token,
        "mug": mug,
        "kettle": kettle,
        "pot": pot,
        "draft": draft,
        "tenant": tenant_a,
        "secret_code": secret["code"],
    }


def test_off_unless_the_module_is_on(client, shelf) -> None:
    assert compare(client, [shelf["mug"]["id"]]).status_code == 403


def test_side_by_side_in_the_store_attribute_order(
    client, shelf, tenant_a, make_plan, make_customer
) -> None:
    enable(tenant_a, make_plan, modules=("comparison",), name="comparison")
    mug, kettle, pot = shelf["mug"], shelf["kettle"], shelf["pot"]
    with tenant_context(tenant_a.tenant):
        for i, stars in enumerate((5, 4)):
            u = make_customer(tenant_a, f"r{i}@example.com")
            Review.objects.create(product_id=mug["id"], customer=u, rating=stars, author_name="R")
        u = make_customer(tenant_a, "hidden@example.com")
        Review.objects.create(
            product_id=mug["id"], customer=u, rating=1, author_name="H", status="hidden"
        )

    r = compare(client, [kettle["id"], mug["id"], pot["id"]])
    assert r.status_code == 200, r.json()
    body = r.json()
    # The order asked for; mixed categories line up in one list of attributes.
    assert [p["name"] for p in body["products"]] == ["Kettle", "Mug", "Pot"]
    assert [a["code"] for a in body["attributes"]] == [
        "warranty",
        "height",
        "capacity",
        "finish",
        "material",
    ]
    k, m, p = body["products"]
    assert m["values"] == {"capacity": "350", "finish": "Matte", "material": "Ceramic"}
    assert k["values"] == {"warranty": "1 year", "capacity": "1500", "material": "Steel"}
    assert p["values"] == {"height": "30"}
    assert shelf["secret_code"] not in m["values"]  # not a specification
    assert (m["rating"], m["review_count"]) == (4.5, 2)  # published reviews only
    assert (k["rating"], k["review_count"]) == (None, 0)
    assert k["price_min"] == "1200.00" and k["compare_at_price"] == "1500.00"
    assert m["brand"] == "Clayworks" and m["availability"] in (
        "in_stock",
        "low_stock",
        "out_of_stock",
    )
    assert m["variant_id"] == mug["variants"][0]["id"]

    # Only attributes someone has: comparing two kitchen products drops Height.
    two = compare(client, [mug["id"], kettle["id"]]).json()
    assert [a["code"] for a in two["attributes"]] == ["warranty", "capacity", "finish", "material"]


def test_limit_hidden_products_and_bad_ids(client, shelf, tenant_a, tenant_b, make_plan) -> None:
    enable(tenant_a, make_plan, modules=("comparison",), name="comparison")
    s = shelf
    five = [s["mug"]["id"], s["kettle"]["id"], s["pot"]["id"], s["draft"]["id"], str(uuid.uuid4())]
    r = compare(client, five)
    assert r.status_code == 400 and "at most 4" in r.json()["detail"]
    # Duplicates count once; junk is ignored; a draft and an unknown id are left out.
    r = compare(client, [s["mug"]["id"], s["mug"]["id"], "nope", s["draft"]["id"], uuid.uuid4()])
    assert [p["name"] for p in r.json()["products"]] == ["Mug"]
    assert compare(client, []).json() == {"products": [], "attributes": []}
    # A product taken off sale disappears from the comparison.
    with tenant_context(tenant_a.tenant):
        Product.objects.filter(pk=s["kettle"]["id"]).update(status=Product.Status.ARCHIVED)
    assert [
        p["name"] for p in compare(client, [s["kettle"]["id"], s["pot"]["id"]]).json()["products"]
    ] == ["Pot"]

    # Another store cannot see these products, even with the module on.
    enable(tenant_b, make_plan, modules=("comparison",), name="comparison-b")
    assert compare(client, [s["mug"]["id"]], slug="bravo").json()["products"] == []


def test_products_with_options_are_chosen_on_their_page(client, shelf, tenant_a, make_plan) -> None:
    enable(tenant_a, make_plan, modules=("comparison",), name="comparison")
    token = shelf["token"]
    size = make_attr(
        client,
        token,
        name="Size",
        type="dropdown",
        is_variant=True,
        options=[{"label": "S"}, {"label": "M"}],
    )
    cat = make_cat(client, token, "Clothes")
    call(
        client,
        "put",
        f"/catalog/categories/{cat['id']}/attributes",
        token,
        {"attributes": [size["id"]]},
    )
    rows = call(
        client,
        "post",
        "/catalog/products/variant-matrix",
        token,
        {"name": "Tee", "price": "300", "categories": [cat["id"]], "options": {"size": ["s", "m"]}},
    ).json()
    tee = make_product(
        client,
        token,
        name="Tee",
        type="variable",
        status="active",
        primary_category=cat["id"],
        variant_attributes=["size"],
        variants=rows,
    )
    body = compare(client, [tee["id"]]).json()
    assert body["products"][0]["variant_id"] is None
    assert [a["code"] for a in body["attributes"]] == []  # the size is chosen, not compared
