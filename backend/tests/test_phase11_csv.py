"""Phase 11: product CSV export and import (dry run, apply, row errors)."""

# ruff: noqa: F811  (the ``setup`` fixture is imported from the Phase 5 tests)
from __future__ import annotations

import csv
import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.catalog.models import ImportJob, Product, ProductVariant
from core.tenant_context import tenant_context

from .test_phase3_rbac import make_staff, token_for
from .test_phase4_builder import owner
from .test_phase5_catalog import C, call, make_product, setup  # noqa: F401

pytestmark = pytest.mark.django_db
IMP = f"{C}/imports"


def export(client, token, slug="alpha") -> list[dict[str, str]]:
    r = call(client, "get", f"{IMP}/export", token, slug=slug)
    assert r.status_code == 200, r.content[:300]
    assert r["Content-Type"].startswith("text/csv")
    text = r.content.decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def to_csv(rows: list[dict[str, str]], columns: list[str] | None = None) -> bytes:
    columns = columns or list(rows[0])
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def upload(client, token, data: bytes, capture, name="products.csv", slug="alpha"):
    with capture(execute=True):
        r = call(
            client,
            "post",
            IMP,
            token,
            {"file": SimpleUploadedFile(name, data, content_type="text/csv")},
            slug=slug,
            fmt="multipart",
        )
    assert r.status_code == 201, r.json()
    job = call(client, "get", f"{IMP}/{r.json()['id']}", token, slug=slug).json()
    return job


def apply(client, token, job, capture):
    with capture(execute=True):
        r = call(client, "post", f"{IMP}/{job['id']}/apply", token)
    assert r.status_code == 200, r.json()
    return call(client, "get", f"{IMP}/{job['id']}", token).json()


@pytest.fixture
def catalog(client, setup):
    s, token = setup, setup["token"]
    polo = make_product(
        client,
        token,
        name="Polo",
        type="variable",
        status="active",
        primary_category=s["polo"]["id"],
        variant_attributes=["color"],
        attributes={"fabric": "Pique", "organic": True, "gsm": 180},
        variants=[
            {"sku": "P-R", "price": "499.00", "options": {"color": "red"}},
            {"sku": "P-B", "price": "549.00", "options": {"color": "blue"}, "cost": "200"},
        ],
    )
    mug = make_product(
        client, token, name="Mug", variants=[{"sku": "MUG-1", "price": "250", "barcode": "890"}]
    )
    return {**s, "polo": polo, "mug": mug, "cat_polo": s["polo"]}


def test_export_then_reimport_changes_nothing(
    client, catalog, django_capture_on_commit_callbacks
) -> None:
    token = catalog["token"]
    rows = export(client, token)
    assert [r["sku"] for r in rows] == ["MUG-1", "P-R", "P-B"]
    polo = next(r for r in rows if r["sku"] == "P-R")
    assert polo["handle"] == "polo" and polo["category"] == "polo"
    assert (polo["option:color"], polo["attr:fabric"], polo["attr:organic"]) == (
        "red",
        "Pique",
        "yes",
    )
    assert polo["attr:gsm"] == "180" and polo["is_default"] == "yes"

    job = upload(client, token, to_csv(rows), django_capture_on_commit_callbacks)
    assert job["status"] == "ready" and job["row_count"] == 3
    assert job["summary"] == {"create": 0, "update": 0, "unchanged": 2, "error": 0}
    r = call(client, "post", f"{IMP}/{job['id']}/apply", token)
    assert r.status_code == 409 and r.json()["code"] == "nothing_to_do"


def test_dry_run_writes_nothing_then_apply_updates_by_sku(
    client, catalog, tenant_a, django_capture_on_commit_callbacks
) -> None:
    token = catalog["token"]
    rows = export(client, token)
    for r in rows:
        if r["sku"] == "P-B":
            r["price"] = "599"
            r["name"] = "Polo shirt"  # product columns come from the first row only
        if r["sku"] == "P-R":
            r["name"] = "Polo shirt"
            r["attr:fabric"] = "Jersey"
    job = upload(client, token, to_csv(rows), django_capture_on_commit_callbacks)
    assert job["summary"] == {"create": 0, "update": 1, "unchanged": 1, "error": 0}
    with tenant_context(tenant_a.tenant):
        assert Product.objects.get(slug="polo").name == "Polo"  # dry run: nothing written
        assert ProductVariant.objects.get(sku="P-B").price == 549

    done = apply(client, token, job, django_capture_on_commit_callbacks)
    assert done["status"] == "done" and done["summary"]["update"] == 1
    with tenant_context(tenant_a.tenant):
        p = Product.objects.get(slug="polo")
        assert p.name == "Polo shirt" and p.attributes["fabric"] == "Jersey"
        assert p.attributes["organic"] is True  # untouched values stay
        v = ProductVariant.objects.get(sku="P-B")
        assert str(v.price) == "599.00" and str(v.cost) == "200.00"
        assert p.variants.count() == 2


def test_new_rows_create_products_and_add_variants(
    client, catalog, tenant_a, django_capture_on_commit_callbacks
) -> None:
    token = catalog["token"]
    columns = ["handle", "name", "category", "sku", "price", "option:color", "attr:fabric"]
    rows = [
        # A new variant for the existing Polo (matched by handle).
        {"handle": "polo", "sku": "P-G", "price": "499", "option:color": "green"},
        # A brand-new variable product.
        {
            "handle": "tee",
            "name": "Tee",
            "category": "polo",
            "sku": "T-R",
            "price": "299",
            "option:color": "red",
            "attr:fabric": "Cotton",
        },
        {"handle": "tee", "sku": "T-B", "price": "299", "option:color": "blue"},
    ]
    job = upload(client, token, to_csv(rows, columns), django_capture_on_commit_callbacks)
    by_handle = {r["handle"]: r for r in job["results"]}
    # "green" is not an option of Color: reported on its row and column.
    assert by_handle["polo"]["action"] == "error"
    assert by_handle["polo"]["errors"][0]["row"] == 2
    assert by_handle["polo"]["errors"][0]["column"] == "option:color"
    assert by_handle["tee"]["action"] == "create"

    rows[0]["option:color"] = "blue"  # P-B already is blue
    job = upload(client, token, to_csv(rows, columns), django_capture_on_commit_callbacks)
    assert {r["handle"]: r["action"] for r in job["results"]}["polo"] == "error"
    rows.pop(0)
    job = upload(client, token, to_csv(rows, columns), django_capture_on_commit_callbacks)
    assert job["summary"] == {"create": 1, "update": 0, "unchanged": 0, "error": 0}
    apply(client, token, job, django_capture_on_commit_callbacks)
    with tenant_context(tenant_a.tenant):
        tee = Product.objects.get(slug="tee")
        assert tee.type == "variable" and tee.status == "draft"
        assert tee.variant_attributes == ["color"]
        assert sorted(v.sku for v in tee.variants.all()) == ["T-B", "T-R"]
        assert tee.variants.get(sku="T-R").is_default


def test_row_errors_and_error_report(client, catalog, django_capture_on_commit_callbacks) -> None:
    token = catalog["token"]
    columns = ["handle", "name", "category", "sku", "price", "attr:nope"]
    rows = [
        {"handle": "a", "name": "A", "sku": "A-1", "price": "abc"},
        {"handle": "b", "name": "B", "category": "missing", "sku": "B-1", "price": "10"},
        {"handle": "c", "name": "C", "sku": "A-1", "price": "10"},
        {"handle": "d", "name": "D", "sku": "MUG-1", "price": "10"},  # SKU of another product
    ]
    job = upload(client, token, to_csv(rows, columns), django_capture_on_commit_callbacks)
    assert job["summary"]["error"] == 4 and job["summary"]["create"] == 0
    errs = {r["handle"]: r["errors"] for r in job["results"]}
    assert errs["a"][0]["column"] in ("price", "attr:nope")
    assert any(e["column"] == "category" for e in errs["b"])
    assert errs["c"][0]["message"].startswith("SKU repeated")
    report = call(client, "get", f"{IMP}/{job['id']}/errors", token)
    text = report.content.decode("utf-8-sig")
    assert text.startswith("row,handle,column,message") and "SKU repeated" in text


@pytest.mark.parametrize(
    ("data", "problem"),
    [
        (b"name,price\nA,1\n", "needs a 'sku' column"),
        (b"sku,colour\nA,1\n", "Unknown column: colour"),
        (b"sku\n", "no product rows"),
    ],
)
def test_file_level_problems(client, setup, data, problem, django_capture_on_commit_callbacks):
    job = upload(client, setup["token"], data, django_capture_on_commit_callbacks)
    assert job["status"] == "failed" and problem in job["problem"]


def test_upload_limits(client, setup) -> None:
    token = setup["token"]
    bad = SimpleUploadedFile("x.csv", "sku\n\xe9".encode("latin-1"), content_type="text/csv")
    r = call(client, "post", IMP, token, {"file": bad}, fmt="multipart")
    assert r.status_code == 400 and r.json()["code"] == "bad_encoding"
    big = SimpleUploadedFile("x.csv", b"sku\n" + b"A" * (5 * 1024 * 1024), content_type="text/csv")
    r = call(client, "post", IMP, token, {"file": big}, fmt="multipart")
    assert r.status_code == 400


def test_csv_injection_is_neutralised_and_round_trips(
    client, setup, tenant_a, django_capture_on_commit_callbacks
) -> None:
    token = setup["token"]
    make_product(client, token, name="=HYPERLINK(1)", variants=[{"sku": "X-1", "price": "5"}])
    rows = export(client, token)
    assert rows[0]["name"] == "'=HYPERLINK(1)"
    job = upload(client, token, to_csv(rows), django_capture_on_commit_callbacks)
    assert job["summary"]["unchanged"] == 1


def test_permissions_scope_and_isolation(
    client, catalog, tenant_a, tenant_b, django_capture_on_commit_callbacks
) -> None:
    viewer = make_staff(
        tenant_a.tenant, "viewer@alpha.test", grants={"catalog.product.view": "all"}
    )
    t = token_for(client, viewer.email)
    assert call(client, "get", f"{IMP}/export", t).status_code == 403
    assert call(client, "get", IMP, t).status_code == 403

    # Import permission but products only within their own scope: others' products are refused.
    own = make_staff(
        tenant_a.tenant,
        "own@alpha.test",
        grants={
            "catalog.product.import": "all",
            "catalog.product.edit": "own",
            "catalog.product.create": "all",
            "catalog.product.view": "all",
        },
    )
    t = token_for(client, own.email)
    rows = [{"handle": "mug", "name": "Mug", "sku": "MUG-1", "price": "1"}]
    job = upload(client, t, to_csv(rows), django_capture_on_commit_callbacks)
    assert job["results"][0]["errors"][0]["message"] == "You cannot edit this product."

    other = owner(client, slug="bravo")
    assert call(client, "get", f"{IMP}/{job['id']}", other, slug="bravo").status_code == 404
    assert export(client, other, slug="bravo") == []
    with tenant_context(tenant_a.tenant):
        assert ImportJob.objects.count() == 1
