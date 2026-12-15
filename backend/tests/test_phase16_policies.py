"""Phase 16: store policies (terms, privacy, refund, shipping)."""

from __future__ import annotations

import pytest

from .conftest import bearer, host
from .test_phase3_rbac import make_staff, token_for
from .test_phase4_builder import owner

pytestmark = pytest.mark.django_db
A = "/api/v1/admin"
S = "/api/v1/store"


def call(client, method, path, token, data=None, slug="alpha"):
    kwargs = {"format": "json"} if method != "get" else {}
    return getattr(client, method)(
        f"{A}{path}", data or {}, HTTP_HOST=host(slug), **kwargs, **bearer(token)
    )


def public(client, path, slug="alpha"):
    return client.get(f"{S}{path}", HTTP_HOST=host(slug))


def filled(body: str) -> str:
    """Replace every [[...]] marker, as a store would."""
    import re

    return re.sub(r"\[\[[^\]]+\]\]", "filled in", body)


def test_template_save_publish_and_public_page(client, tenant_a):
    token = owner(client)
    listing = call(client, "get", "/policies", token).json()
    assert [p["kind"] for p in listing] == ["terms", "privacy", "refund", "shipping"]
    assert not any(p["exists"] for p in listing)

    tpl = call(client, "get", "/policies/privacy/template", token).json()
    assert "Alpha" in tpl["body"] and "[[" in tpl["body"]

    # A draft with markers saves, but cannot be published.
    r = call(client, "put", "/policies/privacy", token, tpl)
    assert r.status_code == 200 and r.json()["published"] is False
    assert "privacy contact email" in r.json()["placeholders"]
    r = call(client, "post", "/policies/privacy/publish", token, {"published": True})
    assert r.status_code == 400 and "body" in r.json()["fields"]
    assert public(client, "/policies/privacy").status_code == 404

    # Filled in: publishable, public, and linked from bootstrap.
    call(client, "put", "/policies/privacy", token, {**tpl, "body": filled(tpl["body"])})
    r = call(client, "post", "/policies/privacy/publish", token, {"published": True})
    assert r.status_code == 200 and r.json()["published"] is True
    page = public(client, "/policies/privacy")
    assert page.status_code == 200 and page.json()["title"] == "Privacy policy"
    boot = public(client, "/bootstrap").json()
    assert boot["policies"] == [{"kind": "privacy", "title": "Privacy policy"}]

    # A published policy cannot be saved back to an incomplete text.
    r = call(client, "put", "/policies/privacy", token, {**tpl})
    assert r.status_code == 400
    assert public(client, "/policies/privacy").json()["body"] == filled(tpl["body"])

    # Unpublish hides it again.
    call(client, "post", "/policies/privacy/publish", token, {"published": False})
    assert public(client, "/policies/privacy").status_code == 404
    assert public(client, "/bootstrap").json()["policies"] == []


def test_policies_are_isolated_between_stores(client, tenant_a, tenant_b):
    token = owner(client)
    call(client, "put", "/policies/terms", token, {"title": "Alpha terms", "body": "Be nice."})
    call(client, "post", "/policies/terms/publish", token, {"published": True})
    assert public(client, "/policies/terms").json()["title"] == "Alpha terms"
    assert public(client, "/policies/terms", slug="bravo").status_code == 404
    bravo = owner(client, "bravo")
    listing = call(client, "get", "/policies", bravo, slug="bravo").json()
    assert not any(p["exists"] for p in listing)
    # Bravo's template names Bravo, not Alpha.
    tpl = call(client, "get", "/policies/terms/template", bravo, slug="bravo").json()
    assert "Bravo" in tpl["body"] and "Alpha" not in tpl["body"]


def test_unknown_kind_and_validation(client, tenant_a):
    token = owner(client)
    assert call(client, "get", "/policies/cookies", token).status_code == 404
    assert public(client, "/policies/cookies").status_code == 404
    r = call(client, "put", "/policies/terms", token, {"title": " ", "body": ""})
    assert r.status_code == 400 and {"title", "body"} <= set(r.json()["fields"])
    assert call(client, "get", "/policies/terms", token).status_code == 404


def test_body_is_returned_as_text_not_html(client, tenant_a):
    """The API stores and returns text; the storefront renders it without raw HTML."""
    token = owner(client)
    body = "<script>alert(1)</script>\n\n[x](javascript:alert(1))"
    call(client, "put", "/policies/terms", token, {"title": "T", "body": body})
    call(client, "post", "/policies/terms/publish", token, {"published": True})
    r = public(client, "/policies/terms")
    assert r["Content-Type"].startswith("application/json")
    assert r.json()["body"] == body


def test_permissions(client, tenant_a):
    make_staff(tenant_a.tenant, "viewer@alpha.test", grants={"policies.policy.view": "all"})
    make_staff(
        tenant_a.tenant,
        "editor@alpha.test",
        grants={"policies.policy.view": "all", "policies.policy.edit": "all"},
    )
    viewer = token_for(client, "viewer@alpha.test")
    editor = token_for(client, "editor@alpha.test")
    assert call(client, "get", "/policies", viewer).status_code == 200
    body = {"title": "T", "body": "Text"}
    assert call(client, "put", "/policies/terms", viewer, body).status_code == 403
    assert call(client, "put", "/policies/terms", editor, body).status_code == 200
    r = call(client, "post", "/policies/terms/publish", editor, {"published": True})
    assert r.status_code == 403
