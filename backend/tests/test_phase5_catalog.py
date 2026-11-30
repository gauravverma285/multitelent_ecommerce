"""Phase 5: categories, dynamic attributes, products, variants, bundles, files, public catalog."""

from __future__ import annotations

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from PIL import Image

from apps.catalog.attributes import AttributeSpec, AttributeValueError, clean_value, clean_values
from apps.catalog.models import Category, Product, ProductCategory, ProductVariant
from apps.subscriptions.services import assign_plan, tenant_usage
from core.tenant_context import rls_bypass, tenant_context

from .conftest import bearer, host
from .test_phase3_rbac import make_staff, token_for
from .test_phase4_builder import call as builder_call
from .test_phase4_builder import owner

pytestmark = pytest.mark.django_db
C = "/catalog"


def call(client, method, path, token, data=None, slug="alpha", fmt="json"):
    """Store-admin API call (``/api/v1/admin``); ``/media`` goes to the builder media library."""
    if path.startswith("/media"):
        return builder_call(client, method, path, token, data, slug=slug, fmt=fmt)
    kwargs = {"format": fmt} if method != "get" and fmt else {}
    return getattr(client, method)(
        f"/api/v1/admin{path}",
        data if data is not None else {},
        HTTP_HOST=host(slug),
        **kwargs,
        **bearer(token),
    )


def get(client, path, slug="alpha", **params):
    return client.get(f"/api/v1/store/catalog{path}", params, HTTP_HOST=host(slug))


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 20, 30)).save(buf, "PNG")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Attribute value validation (unit)
# ---------------------------------------------------------------------------
SPECS = {
    "text": AttributeSpec("t", "T", "text"),
    "number": AttributeSpec("n", "N", "number"),
    "dropdown": AttributeSpec("d", "D", "dropdown", options=("red", "blue")),
    "multi_select": AttributeSpec("m", "M", "multi_select", options=("a", "b", "c")),
    "boolean": AttributeSpec("b", "B", "boolean"),
    "date": AttributeSpec("dt", "Dt", "date"),
    "color": AttributeSpec("c", "C", "color"),
    "measurement": AttributeSpec("w", "W", "measurement", units=("kg", "g")),
    "range": AttributeSpec("r", "R", "range"),
    "image": AttributeSpec("i", "I", "image"),
}
ASSET = "0190a4b2-0000-7000-8000-000000000001"


@pytest.mark.parametrize(
    ("kind", "value", "expected"),
    [
        ("text", "  hello\tworld ", "hello world"),
        ("number", "12.50", 12.5),
        ("number", 3, 3),
        ("dropdown", "red", "red"),
        ("multi_select", ["c", "a", "a"], ["a", "c"]),
        ("boolean", True, True),
        ("date", "2026-01-31", "2026-01-31"),
        ("color", "#AABBCC", "#aabbcc"),
        ("measurement", {"value": "1.5", "unit": "kg"}, {"value": 1.5, "unit": "kg"}),
        ("range", {"min": 1, "max": 4}, {"min": 1, "max": 4}),
        ("image", ASSET, ASSET),
    ],
)
def test_attribute_values_clean_to_canonical_form(kind, value, expected) -> None:
    spec = SPECS[kind]
    out = clean_value(spec, value, known_assets={ASSET})
    assert out == expected
    assert clean_value(spec, out, known_assets={ASSET}) == out  # idempotent


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("text", "bad\x00char"),
        ("text", "x" * 501),
        ("number", "NaN"),
        ("number", "1e20"),
        ("number", True),
        ("dropdown", "green"),
        ("multi_select", "a"),
        ("boolean", "yes"),
        ("date", "31/01/2026"),
        ("color", "red;}"),
        ("measurement", {"value": 1, "unit": "lb"}),
        ("range", {"min": 5, "max": 1}),
        ("image", "0190a4b2-0000-7000-8000-000000000999"),  # not this tenant's asset
        ("image", "../../etc/passwd"),
    ],
)
def test_attribute_values_reject_invalid(kind, value) -> None:
    with pytest.raises(AttributeValueError):
        clean_value(SPECS[kind], value, known_assets={ASSET})


def test_clean_values_required_defaults_and_unknown_codes() -> None:
    specs = {
        "material": AttributeSpec("material", "Material", "text", is_required=True),
        "color": AttributeSpec("color", "Color", "dropdown", options=("red",), default_value="red"),
    }
    cleaned, errors = clean_values(specs, {"nope": 1})
    assert errors == {
        "attributes.nope": "This attribute does not apply to the product's categories.",
        "attributes.material": "Required.",
    }
    cleaned, errors = clean_values(specs, {"material": "Cotton"})
    assert errors == {} and cleaned == {"material": "Cotton", "color": "red"}
    _, errors = clean_values(specs, {}, enforce_required=False)
    assert errors == {}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def make_attr(client, token, **data):
    r = call(client, "post", f"{C}/attributes", token, data)
    assert r.status_code == 201, r.json()
    return r.json()


def make_cat(client, token, name, parent=None, **extra):
    r = call(client, "post", f"{C}/categories", token, {"name": name, "parent": parent, **extra})
    assert r.status_code == 201, r.json()
    return r.json()


def product_payload(name="Tee", **over):
    body = {
        "name": name,
        "type": "simple",
        "fulfilment": "physical",
        "variants": [{"sku": f"{name[:3].upper()}-1", "price": "499.00"}],
    }
    body.update(over)
    return body


def make_product(client, token, slug="alpha", **over):
    r = call(client, "post", f"{C}/products", token, product_payload(**over), slug=slug)
    assert r.status_code == 201, r.json()
    return r.json()


@pytest.fixture
def setup(client, tenant_a):
    """Apparel > Shirts > Polo, with a color (variant) and size (variant) and fabric (text)."""
    token = owner(client)
    color = make_attr(
        client,
        token,
        name="Color",
        type="dropdown",
        is_variant=True,
        is_filterable=True,
        options=[{"label": "Red", "swatch": "#ff0000"}, {"label": "Blue", "swatch": "#0000ff"}],
    )
    size = make_attr(
        client,
        token,
        name="Size",
        type="dropdown",
        is_variant=True,
        options=[{"label": "S"}, {"label": "M"}, {"label": "L"}],
    )
    fabric = make_attr(
        client, token, name="Fabric", type="text", is_required=True, is_searchable=True
    )
    organic = make_attr(client, token, name="Organic", type="boolean", is_filterable=True)
    gsm = make_attr(client, token, name="GSM", type="number", is_filterable=True)
    apparel = make_cat(client, token, "Apparel")
    shirts = make_cat(client, token, "Shirts", apparel["id"])
    polo = make_cat(client, token, "Polo", shirts["id"])
    r = call(
        client,
        "put",
        f"{C}/categories/{apparel['id']}/attributes",
        token,
        {"attributes": [color["id"], size["id"], fabric["id"], organic["id"], gsm["id"]]},
    )
    assert r.status_code == 200, r.json()
    return {
        "token": token,
        "color": color,
        "size": size,
        "fabric": fabric,
        "apparel": apparel,
        "shirts": shirts,
        "polo": polo,
    }


# ---------------------------------------------------------------------------
# Attributes
# ---------------------------------------------------------------------------
def test_attribute_rules(client, tenant_a) -> None:
    token = owner(client)
    bad = call(
        client,
        "post",
        f"{C}/attributes",
        token,
        {"name": "Notes", "type": "text", "is_variant": True, "is_filterable": True},
    )
    assert bad.status_code == 400
    assert set(bad.json()["fields"]) == {"is_variant", "is_filterable"}
    no_opts = call(client, "post", f"{C}/attributes", token, {"name": "Fit", "type": "dropdown"})
    assert no_opts.status_code == 400 and "options" in no_opts.json()["fields"]
    units = call(
        client,
        "post",
        f"{C}/attributes",
        token,
        {"name": "Weight", "type": "measurement", "units": ["kg", "<b>"]},
    )
    assert units.status_code == 400 and "units" in units.json()["fields"]

    a = make_attr(
        client,
        token,
        name="Weight",
        type="measurement",
        units=["kg", "g"],
        default_value={"value": 1, "unit": "kg"},
    )
    assert a["code"] == "weight" and a["default_value"] == {"value": 1, "unit": "kg"}
    dup = call(client, "post", f"{C}/attributes", token, {"name": "Weight", "type": "text"})
    assert dup.status_code == 409
    change = call(client, "patch", f"{C}/attributes/{a['id']}", token, {"type": "text"})
    assert change.status_code == 400 and "type" in change.json()["fields"]
    bad_default = call(
        client,
        "patch",
        f"{C}/attributes/{a['id']}",
        token,
        {"default_value": {"value": 1, "unit": "lb"}},
    )
    assert bad_default.status_code == 400


def test_options_and_attributes_in_use_are_protected(client, setup) -> None:
    s, token = setup, setup["token"]
    make_product(
        client,
        token,
        name="Polo",
        type="variable",
        primary_category=s["polo"]["id"],
        variant_attributes=["color"],
        attributes={"fabric": "Pique"},
        variants=[{"sku": "P-R", "price": "10", "options": {"color": "red"}}],
    )
    r = call(
        client,
        "patch",
        f"{C}/attributes/{s['color']['id']}",
        token,
        {"options": [{"value": "blue", "label": "Blue"}]},
    )
    assert r.status_code == 409  # "red" is used by a variant
    assert call(client, "delete", f"{C}/attributes/{s['fabric']['id']}", token).status_code == 409
    assert (
        call(
            client, "patch", f"{C}/attributes/{s['color']['id']}", token, {"is_variant": False}
        ).status_code
        == 409
    )
    ok = call(
        client,
        "patch",
        f"{C}/attributes/{s['color']['id']}",
        token,
        {
            "options": [
                {"value": "red", "label": "Crimson"},
                {"value": "blue", "label": "Blue"},
                {"label": "Green"},
            ]
        },
    )
    assert ok.status_code == 200, ok.json()
    assert [o["label"] for o in ok.json()["options"]] == ["Crimson", "Blue", "Green"]


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------
def test_category_tree_moves_reorders_and_refuses_cycles(client, setup, tenant_a) -> None:
    s, token = setup, setup["token"]
    assert s["polo"]["depth"] == 2
    kids = make_cat(client, token, "Kids")
    # Move Shirts (with Polo) under Kids: the subtree follows.
    r = call(client, "patch", f"{C}/categories/{s['shirts']['id']}", token, {"parent": kids["id"]})
    assert r.status_code == 200, r.json()
    tree = {c["slug"]: c for c in call(client, "get", f"{C}/categories", token).json()}
    assert tree["shirts"]["parent"] == kids["id"] and tree["polo"]["depth"] == 2
    order = [c["slug"] for c in call(client, "get", f"{C}/categories", token).json()]
    assert order.index("kids") < order.index("shirts") < order.index("polo")

    cycle = call(
        client, "patch", f"{C}/categories/{kids['id']}", token, {"parent": s["polo"]["id"]}
    )
    assert cycle.status_code == 400 and "parent" in cycle.json()["fields"]
    own = call(client, "patch", f"{C}/categories/{kids['id']}", token, {"parent": kids["id"]})
    assert own.status_code == 400

    # The database refuses a cycle even if application code is bypassed.
    with tenant_context(tenant_a.tenant), pytest.raises(DatabaseError), transaction.atomic():
        Category.objects.filter(pk=kids["id"]).update(parent_id=s["polo"]["id"])

    # Reorder roots: Apparel, Kids -> Kids, Apparel.
    def roots() -> list[str]:
        cats = call(client, "get", f"{C}/categories", token).json()
        return [c["slug"] for c in cats if c["parent"] is None]

    assert roots() == ["apparel", "kids"]
    assert (
        call(
            client, "post", f"{C}/categories/{kids['id']}/move", token, {"direction": "up"}
        ).status_code
        == 200
    )
    assert roots() == ["kids", "apparel"]

    assert call(client, "delete", f"{C}/categories/{kids['id']}", token).status_code == 409
    taken = call(client, "post", f"{C}/categories", token, {"name": "Kids"})
    assert taken.status_code == 409
    assert call(client, "delete", f"{C}/categories/{s['polo']['id']}", token).status_code == 204


def test_attributes_are_inherited_down_the_tree(client, setup) -> None:
    s, token = setup, setup["token"]
    r = call(client, "get", f"{C}/attributes/applicable", token, {"categories": s["polo"]["id"]})
    assert [a["code"] for a in r.json()] == ["color", "size", "fabric", "organic", "gsm"]
    assert r.json()[0]["options"][0] == {"value": "red", "label": "Red", "swatch": "#ff0000"}
    other = make_cat(client, token, "Books")
    r = call(client, "get", f"{C}/attributes/applicable", token, {"categories": other["id"]})
    assert r.json() == []
    glob = make_attr(client, token, name="Warranty", type="text", is_global=True)
    r = call(client, "get", f"{C}/attributes/applicable", token, {"categories": other["id"]})
    assert [a["code"] for a in r.json()] == [glob["code"]]


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------
def test_simple_product_validation_and_activation(client, setup) -> None:
    s, token = setup, setup["token"]
    draft = make_product(client, token, name="Basic Tee", primary_category=s["polo"]["id"])
    assert draft["status"] == "draft" and draft["slug"] == "basic-tee"
    assert draft["price_min"] == "499.00" and draft["variants"][0]["is_default"] is True

    body = product_payload(
        "Basic Tee",
        primary_category=s["polo"]["id"],
        status="active",
        variants=[{"id": draft["variants"][0]["id"], "sku": "BAS-1", "price": "499.00"}],
    )
    r = call(client, "put", f"{C}/products/{draft['id']}", token, body)
    assert r.status_code == 400 and r.json()["fields"] == {"attributes.fabric": ["Required."]}

    body["attributes"] = {"fabric": "Cotton", "organic": True, "gsm": "180", "unknown": 1}
    r = call(client, "put", f"{C}/products/{draft['id']}", token, body)
    assert r.status_code == 400 and "attributes.unknown" in r.json()["fields"]
    del body["attributes"]["unknown"]
    r = call(client, "put", f"{C}/products/{draft['id']}", token, body)
    assert r.status_code == 200, r.json()
    p = r.json()
    assert p["status"] == "active" and p["published_at"]
    assert p["attributes"] == {"fabric": "Cotton", "organic": True, "gsm": 180}

    bad = call(
        client,
        "post",
        f"{C}/products",
        token,
        product_payload(
            "X",
            variants=[{"sku": "bad sku!", "price": "-1", "compare_at_price": "0"}],
            slug="basic-tee",
        ),
    )
    assert bad.status_code == 400
    assert {"variants[0].sku", "variants[0].price"} <= set(bad.json()["fields"])
    two = call(
        client,
        "post",
        f"{C}/products",
        token,
        product_payload("Y", variants=[{"sku": "Y1", "price": "1"}, {"sku": "Y2", "price": "1"}]),
    )
    assert two.status_code == 400 and "variants" in two.json()["fields"]
    slug = call(client, "post", f"{C}/products", token, product_payload("Basic Tee"))
    assert slug.status_code == 409


def test_blank_fields_get_field_level_errors(client, tenant_a) -> None:
    token = owner(client)
    r = call(
        client,
        "post",
        f"{C}/products",
        token,
        product_payload("", variants=[{"sku": "", "price": ""}]),
    )
    assert r.status_code == 400
    assert {"name", "variants[0].sku", "variants[0].price"} <= set(r.json()["fields"])
    r = call(client, "post", f"{C}/attributes", token, {"code": "", "name": "Size", "type": "text"})
    assert r.status_code == 201 and r.json()["code"] == "size"


def test_variable_product_matrix_variants_and_sku_rules(client, setup) -> None:
    s, token = setup, setup["token"]
    m = call(
        client,
        "post",
        f"{C}/products/variant-matrix",
        token,
        {
            "name": "Polo Shirt",
            "price": "799",
            "categories": [s["polo"]["id"]],
            "options": {"color": ["red", "blue"], "size": ["s", "m", "l"]},
        },
    )
    assert m.status_code == 200, m.json()
    rows = m.json()
    assert len(rows) == 6 and rows[0]["sku"] == "POLO-SHIRT-RED-S" and rows[0]["is_default"]
    too_many = call(
        client,
        "post",
        f"{C}/products/variant-matrix",
        token,
        {"categories": [s["polo"]["id"]], "options": {"fabric": ["x"]}},
    )
    assert too_many.status_code == 400  # not a variant attribute

    p = make_product(
        client,
        token,
        name="Polo Shirt",
        type="variable",
        primary_category=s["polo"]["id"],
        variant_attributes=["color", "size"],
        attributes={"fabric": "Pique"},
        variants=rows,
    )
    assert len(p["variants"]) == 6 and p["price_min"] == "799.00"

    # Same option combination twice is refused.
    dup = [dict(rows[0]), dict(rows[0], sku="OTHER")]
    r = call(
        client,
        "post",
        f"{C}/products",
        token,
        product_payload(
            "Dup",
            type="variable",
            primary_category=s["polo"]["id"],
            variant_attributes=["color", "size"],
            variants=dup,
        ),
    )
    assert r.status_code == 400 and "variants[1].options" in r.json()["fields"]

    # SKUs are unique per store, case-insensitively.
    clash = call(
        client,
        "post",
        f"{C}/products",
        token,
        product_payload("Other", variants=[{"sku": "polo-shirt-red-s", "price": "1"}]),
    )
    assert clash.status_code == 409

    # Swapping SKUs between two variants of the same product in one save works.
    vs = p["variants"]
    swapped = [dict(v) for v in vs]
    swapped[0]["sku"], swapped[1]["sku"] = vs[1]["sku"], vs[0]["sku"]
    swapped[2]["price"] = "699"
    swapped = swapped[:5]  # and remove the last variant
    body = product_payload(
        "Polo Shirt",
        type="variable",
        primary_category=s["polo"]["id"],
        variant_attributes=["color", "size"],
        attributes={"fabric": "Pique"},
        variants=swapped,
    )
    r = call(client, "put", f"{C}/products/{p['id']}", token, body)
    assert r.status_code == 200, r.json()
    out = r.json()
    assert [v["sku"] for v in out["variants"][:2]] == [vs[1]["sku"], vs[0]["sku"]]
    assert len(out["variants"]) == 5 and out["price_min"] == "699.00"

    not_variant = call(
        client,
        "post",
        f"{C}/products",
        token,
        product_payload(
            "Z",
            type="variable",
            primary_category=s["polo"]["id"],
            variant_attributes=["fabric"],
            variants=[{"sku": "Z1", "price": "1", "options": {"fabric": "x"}}],
        ),
    )
    assert not_variant.status_code == 400 and "variant_attributes" in not_variant.json()["fields"]


def test_bundles_and_product_kinds(client, setup) -> None:
    token = setup["token"]
    tee = make_product(client, token, name="Tee")
    cap = make_product(client, token, name="Cap")
    bundle = make_product(
        client,
        token,
        name="Starter Kit",
        type="bundle",
        bundle_items=[
            {"variant": tee["variants"][0]["id"], "quantity": 2},
            {"variant": cap["variants"][0]["id"], "quantity": 1},
        ],
        variants=[{"sku": "KIT-1", "price": "899"}],
    )
    assert [i["quantity"] for i in bundle["bundle_items"]] == [2, 1]
    nested = call(
        client,
        "post",
        f"{C}/products",
        token,
        product_payload(
            "Mega",
            type="bundle",
            bundle_items=[{"variant": bundle["variants"][0]["id"], "quantity": 1}],
            variants=[{"sku": "MEGA", "price": "1"}],
        ),
    )
    assert nested.status_code == 400
    # A variant inside a bundle cannot be deleted from under it.
    assert call(client, "delete", f"{C}/products/{tee['id']}", token).status_code == 409

    flags = call(
        client,
        "post",
        f"{C}/products",
        token,
        product_payload(
            "Ebook",
            fulfilment="physical",
            is_downloadable=True,
            is_subscription=True,
            is_made_to_order=True,
            lead_time_days=0,
            variants=[{"sku": "EB", "price": "1"}],
        ),
    )
    assert flags.status_code == 400
    assert {"is_downloadable", "subscription_interval", "lead_time_days"} <= set(
        flags.json()["fields"]
    )
    box = make_product(
        client,
        token,
        name="Coffee Box",
        is_subscription=True,
        subscription_interval="month",
        subscription_interval_count=1,
        is_customizable=True,
        customization_fields=[
            {"label": "Gift message", "kind": "textarea", "is_required": False, "max_length": 200}
        ],
        is_made_to_order=True,
        lead_time_days=3,
        variants=[{"sku": "BOX", "price": "1200"}],
    )
    assert box["subscription_interval"] == "month" and box["customization_fields"][0]["label"]


def test_downloadable_files_are_private(client, setup, settings) -> None:
    token = setup["token"]
    p = make_product(
        client,
        token,
        name="Guide",
        fulfilment="digital",
        is_downloadable=True,
        variants=[{"sku": "GUIDE", "price": "99"}],
    )
    activate = call(
        client, "post", f"{C}/products/bulk", token, {"ids": [p["id"]], "action": "activate"}
    )
    assert activate.status_code == 409  # no file yet
    bad = call(
        client,
        "post",
        f"{C}/products/{p['id']}/files",
        token,
        {"file": SimpleUploadedFile("x.exe", b"MZ")},
        fmt="multipart",
    )
    assert bad.status_code == 400
    up = call(
        client,
        "post",
        f"{C}/products/{p['id']}/files",
        token,
        {"file": SimpleUploadedFile("guide.pdf", b"%PDF-1.4 secret")},
        fmt="multipart",
    )
    assert up.status_code == 201, up.json()
    assert "url" not in up.json()
    f = up.json()
    detail = call(client, "get", f"{C}/products/{p['id']}", token).json()
    assert detail["files"][0]["id"] == f["id"] and "url" not in detail["files"][0]
    dl = call(client, "get", f"{C}/products/{p['id']}/files/{f['id']}/download", token)
    assert dl.status_code == 200 and b"".join(dl.streaming_content) == b"%PDF-1.4 secret"
    assert (
        call(
            client, "post", f"{C}/products/bulk", token, {"ids": [p["id"]], "action": "activate"}
        ).status_code
        == 200
    )
    public = get(client, "/products/guide").json()
    assert "files" not in public and public["is_downloadable"] is True


def test_documents_are_pdf_only(client, tenant_a) -> None:
    token = owner(client)
    bad = call(
        client,
        "post",
        f"{C}/documents",
        token,
        {"file": SimpleUploadedFile("a.pdf", b"<html>")},
        fmt="multipart",
    )
    assert bad.status_code == 400
    ok = call(
        client,
        "post",
        f"{C}/documents",
        token,
        {"file": SimpleUploadedFile("sheet.pdf", b"%PDF-1.7 data")},
        fmt="multipart",
    )
    assert ok.status_code == 201 and ok.json()["url"]
    doc = make_attr(client, token, name="Datasheet", type="file", is_global=True)
    p = make_product(client, token, name="Drill", attributes={doc["code"]: ok.json()["id"]})
    assert p["attributes"][doc["code"]] == ok.json()["id"]
    assert call(client, "delete", f"{C}/documents/{ok.json()['id']}", token).status_code == 409


def test_duplicate_bulk_and_media_protection(client, setup) -> None:
    token = setup["token"]
    img = call(
        client,
        "post",
        "/media",
        token,
        {"file": SimpleUploadedFile("p.png", _png(), content_type="image/png")},
        fmt="multipart",
    ).json()
    p = make_product(
        client,
        token,
        name="Mug",
        media=[{"asset": img["id"], "alt": "Mug"}],
        variants=[{"sku": "MUG", "price": "250", "barcode": "8901234567890", "media": [img["id"]]}],
    )
    assert p["media"][0]["url"].startswith("/media/")
    copy = call(client, "post", f"{C}/products/{p['id']}/duplicate", token)
    assert copy.status_code == 201, copy.json()
    c = copy.json()
    assert c["slug"] == "mug-copy" and c["status"] == "draft"
    assert c["variants"][0]["sku"] == "MUG-COPY" and c["variants"][0]["barcode"] == ""
    # An image used by a product cannot be deleted from the media library.
    assert call(client, "delete", f"/media/{img['id']}", token).status_code == 409

    r = call(
        client,
        "post",
        f"{C}/products/bulk",
        token,
        {"ids": [p["id"], c["id"]], "action": "archive"},
    )
    assert r.status_code == 200 and r.json() == {"count": 2}
    lst = call(client, "get", f"{C}/products", token, {"status": "archived"}).json()
    assert lst["count"] == 2
    found = call(client, "get", f"{C}/products", token, {"q": "MUG-COPY"}).json()
    assert [x["slug"] for x in found["results"]] == ["mug-copy"]
    assert call(
        client, "post", f"{C}/products/bulk", token, {"ids": [p["id"], c["id"]], "action": "delete"}
    ).json() == {"count": 2}
    assert call(client, "delete", f"/media/{img['id']}", token).status_code == 204


def test_plan_limits_products_and_usage(client, tenant_a, make_plan) -> None:
    assign_plan(tenant_a.tenant, make_plan("tiny", max_products=1))
    token = owner(client)
    p = make_product(client, token, name="One")
    r = call(client, "post", f"{C}/products", token, product_payload("Two"))
    assert r.status_code == 409 and r.json()["code"] == "plan_limit"
    assert call(client, "post", f"{C}/products/{p['id']}/duplicate", token).status_code == 409
    usage = {u.resource: u.used for u in tenant_usage(tenant_a.tenant)}
    assert usage["products"] == 1


# ---------------------------------------------------------------------------
# Permissions, data scope, tenant isolation
# ---------------------------------------------------------------------------
def test_permissions_and_own_scope(client, setup, tenant_a) -> None:
    owner_token = setup["token"]
    theirs = make_product(client, owner_token, name="Owner Item")
    make_staff(
        tenant_a.tenant,
        "editor@alpha.test",
        grants={
            "catalog.product.view": "own",
            "catalog.product.create": "all",
            "catalog.product.edit": "own",
        },
    )
    token = token_for(client, "editor@alpha.test")
    mine = make_product(client, token, name="Editor Item")
    listed = call(client, "get", f"{C}/products", token).json()
    assert [x["id"] for x in listed["results"]] == [mine["id"]]
    assert call(client, "get", f"{C}/products/{theirs['id']}", token).status_code == 404
    body = product_payload(
        "Editor Item", variants=[{"id": mine["variants"][0]["id"], "sku": "EDI-1", "price": "1"}]
    )
    assert call(client, "put", f"{C}/products/{theirs['id']}", token, body).status_code == 404
    # Activating needs catalog.product.publish.
    r = call(client, "put", f"{C}/products/{mine['id']}", token, dict(body, status="active"))
    assert r.status_code == 403
    assert (
        call(
            client, "post", f"{C}/products/bulk", token, {"ids": [mine["id"]], "action": "activate"}
        ).status_code
        == 403
    )
    assert (
        call(
            client, "post", f"{C}/products/bulk", token, {"ids": [mine["id"]], "action": "delete"}
        ).status_code
        == 403
    )
    assert call(client, "post", f"{C}/categories", token, {"name": "X"}).status_code == 403
    assert call(client, "get", f"{C}/attributes", token).status_code == 403


def test_catalog_is_tenant_isolated(client, setup, tenant_a, tenant_b) -> None:
    s, token = setup, setup["token"]
    a = make_product(
        client,
        token,
        name="Alpha Tee",
        primary_category=s["polo"]["id"],
        attributes={"fabric": "Cotton"},
        status="active",
    )
    b_token = owner(client, "bravo")
    assert call(client, "get", f"{C}/products/{a['id']}", b_token, slug="bravo").status_code == 404
    assert call(client, "get", f"{C}/products", b_token, slug="bravo").json()["count"] == 0
    assert call(client, "get", f"{C}/categories", b_token, slug="bravo").json() == []
    # Referencing another tenant's category or variant is refused.
    r = call(
        client,
        "post",
        f"{C}/products",
        b_token,
        product_payload("Bravo", primary_category=s["polo"]["id"]),
        slug="bravo",
    )
    assert r.status_code == 400 and "primary_category" in r.json()["fields"]
    r = call(
        client,
        "post",
        f"{C}/products",
        b_token,
        product_payload(
            "Kit",
            type="bundle",
            bundle_items=[{"variant": a["variants"][0]["id"], "quantity": 1}],
            variants=[{"sku": "K", "price": "1"}],
        ),
        slug="bravo",
    )
    assert r.status_code == 400
    # Same SKU and slug are fine in another store.
    make_product(
        client,
        b_token,
        slug="bravo",
        name="Alpha Tee",
        variants=[{"sku": a["variants"][0]["sku"], "price": "1"}],
    )
    assert get(client, "/products/alpha-tee", slug="bravo").status_code == 404  # bravo's is draft
    # The database refuses cross-tenant links even with RLS bypassed.
    b_product = Product.objects.none()
    with rls_bypass():
        b_product = Product.objects.get(tenant=tenant_b.tenant)
        with pytest.raises(DatabaseError), transaction.atomic():
            ProductCategory.objects.create(
                tenant=tenant_b.tenant,
                product=b_product,
                category=Category.objects.get(pk=s["polo"]["id"]),
            )
        with pytest.raises(DatabaseError), transaction.atomic():
            ProductVariant.objects.create(
                tenant=tenant_b.tenant, product=Product.objects.get(pk=a["id"]), sku="X", price=1
            )


# ---------------------------------------------------------------------------
# Public catalog
# ---------------------------------------------------------------------------
def test_public_catalog_visibility_filters_search_and_sort(client, setup) -> None:
    s, token = setup, setup["token"]
    rows = call(
        client,
        "post",
        f"{C}/products/variant-matrix",
        token,
        {
            "name": "Polo",
            "price": "800",
            "categories": [s["polo"]["id"]],
            "options": {"color": ["red", "blue"]},
        },
    ).json()
    rows[1]["cost"] = "300"
    polo = make_product(
        client,
        token,
        name="Classic Polo",
        type="variable",
        status="active",
        primary_category=s["polo"]["id"],
        variant_attributes=["color"],
        attributes={"fabric": "Organic pique", "organic": True, "gsm": 220},
        variants=rows,
        brand="Acme",
    )
    make_product(
        client,
        token,
        name="Linen Shirt",
        status="active",
        primary_category=s["shirts"]["id"],
        attributes={"fabric": "Linen", "organic": False, "gsm": 150},
        variants=[{"sku": "LIN-1", "price": "1500", "cost": "700"}],
    )
    make_product(client, token, name="Secret Draft", primary_category=s["shirts"]["id"])

    names = lambda **q: [p["name"] for p in get(client, "/products", **q).json()["results"]]  # noqa: E731
    assert sorted(names()) == ["Classic Polo", "Linen Shirt"]  # drafts are never public
    assert names(category="polo") == ["Classic Polo"]
    assert sorted(names(category="apparel")) == ["Classic Polo", "Linen Shirt"]  # descendants
    assert names(**{"f.color": "blue"}) == ["Classic Polo"]  # via variant options
    assert names(**{"f.organic": "false"}) == ["Linen Shirt"]
    assert names(**{"f.gsm.min": "200"}) == ["Classic Polo"]
    assert names(**{"f.nonexistent": "x"}) != []  # unknown filters are ignored
    assert names(q="pique") == ["Classic Polo"]  # searchable attribute
    assert names(q="LIN-1") == ["Linen Shirt"]  # exact SKU
    assert names(sort="price_desc") == ["Linen Shirt", "Classic Polo"]
    assert names(min_price="1000") == ["Linen Shirt"]
    assert get(client, "/categories/nope").status_code == 404

    cat = get(client, "/categories/polo").json()
    assert [c["slug"] for c in cat["breadcrumb"]] == ["apparel", "shirts", "polo"]
    assert {f["code"] for f in cat["filters"]} == {"color", "organic", "gsm"}

    detail = get(client, "/products/classic-polo").json()
    assert [v["options"]["color"] for v in detail["variants"]] == ["red", "blue"]
    assert detail["variant_attributes"][0]["options"][1]["swatch"] == "#0000ff"
    assert {sp["name"]: sp["value"] for sp in detail["specifications"]} == {
        "Fabric": "Organic pique",
        "Organic": "Yes",
        "GSM": "220",
    }
    # Cost and barcode never appear: check keys and the exact cost value (a bare "300" could
    # occur inside a random UUID and made this assertion flaky).
    flat = str(detail)
    assert all("cost" not in v and "barcode" not in v for v in detail["variants"])
    assert "cost" not in detail and "300.00" not in flat and "barcode" not in flat
    assert get(client, "/products/secret-draft").status_code == 404

    # Deactivating a parent category hides its whole subtree and their products.
    r = call(client, "patch", f"{C}/categories/{s['shirts']['id']}", token, {"is_active": False})
    assert r.status_code == 200
    assert [c["slug"] for c in get(client, "/categories").json()] == ["apparel"]
    assert names() == []
    assert get(client, "/products/classic-polo").status_code == 404
    assert polo["id"]
