"""Phase 12 step 8: what the seller app's multi-variant editor needs from the seller API."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import pytest

from .test_phase5_catalog import call, make_cat, owner, setup  # noqa: F401
from .test_phase8_orders import shop  # noqa: F401
from .test_phase9_marketplace import market, onboard, seller_call  # noqa: F401

pytestmark = pytest.mark.django_db


def test_seller_builds_and_edits_a_variable_product(client, market, setup, tenant_a) -> None:
    seller = onboard(client, market["staff"], tenant_a)
    tok, polo = seller["token"], setup["polo"]["id"]

    attrs = seller_call(client, "get", f"/category-attributes?category={polo}", tok)
    assert attrs.status_code == 200, attrs.json()
    by_code = {a["code"]: a for a in attrs.json()}
    assert set(by_code) == {"color", "size", "fabric"}  # variant ones and required ones
    assert by_code["size"]["is_variant"] and [o["label"] for o in by_code["size"]["options"]] == [
        "S",
        "M",
        "L",
    ]
    assert by_code["fabric"] == {
        "code": "fabric",
        "name": "Fabric",
        "type": "text",
        "is_variant": False,
        "is_required": True,
        "options": [],
    }
    assert seller_call(client, "get", "/category-attributes?category=x", tok).status_code == 400

    body = {"name": "Polo", "price": "799", "categories": [polo], "options": {"size": ["s", "m"]}}
    rows = seller_call(client, "post", "/products/variant-matrix", tok, body)
    assert rows.status_code == 200, rows.json()
    assert [r["sku"] for r in rows.json()] == ["POLO-S", "POLO-M"]
    bad = seller_call(
        client, "post", "/products/variant-matrix", tok, {**body, "options": {"fabric": ["x"]}}
    )
    assert bad.status_code == 400 and "options.fabric" in bad.json()["fields"]

    variants = rows.json()
    variants[1]["price"], variants[1]["compare_at_price"] = "849", "999"
    product = {
        "name": "Polo",
        "type": "variable",
        "fulfilment": "physical",
        "status": "active",
        "primary_category": polo,
        "variant_attributes": ["size"],
        "attributes": {},
        "variants": variants,
    }
    missing = seller_call(client, "post", "/products", tok, product)
    assert missing.status_code == 400 and "attributes.fabric" in missing.json()["fields"]
    r = seller_call(
        client, "post", "/products", tok, {**product, "attributes": {"fabric": "Pique"}}
    )
    assert r.status_code == 201, r.json()
    saved = r.json()
    assert saved["type"] == "variable" and saved["approval_status"] == "pending"
    assert [(v["options"], v["price"]) for v in saved["variants"]] == [
        ({"size": "s"}, "799.00"),
        ({"size": "m"}, "849.00"),
    ]

    # Edit one row and switch another off; ids keep stock attached to the same variant.
    vs = saved["variants"]
    vs[0]["price"], vs[1]["is_active"] = "749", False
    r = seller_call(
        client,
        "put",
        f"/products/{saved['id']}",
        tok,
        {**product, "attributes": saved["attributes"], "variants": vs},
    )
    assert r.status_code == 200, r.json()
    out = r.json()["variants"]
    assert [v["id"] for v in out] == [v["id"] for v in vs]
    assert out[0]["price"] == "749.00" and out[1]["is_active"] is False
