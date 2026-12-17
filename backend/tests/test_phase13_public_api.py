"""Phase 13 step 3: the store's public API with scoped API keys (module ``public_api``)."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.public_api.authentication import ApiKeyRateThrottle
from apps.public_api.models import ApiKey
from core.tenant_context import tenant_context

from .conftest import bearer, host
from .test_phase5_catalog import call
from .test_phase8_orders import add, checkout, customer, shop  # noqa: F401

pytestmark = pytest.mark.django_db
P = "/api/public/v1"


def enable(tenant, make_plan, slug="alpha"):
    from apps.modules.services import set_module_enabled
    from apps.subscriptions.services import assign_plan

    assign_plan(tenant.tenant, make_plan(f"api-{slug}", modules=("public_api",)))
    with tenant_context(tenant.tenant):
        set_module_enabled("public_api", True)


def api(client, method, path, key=None, data=None, slug="alpha", auth=None):
    headers = {"HTTP_AUTHORIZATION": auth or f"Bearer {key}"} if (key or auth) else {}
    kwargs = {"format": "json"} if method != "get" else {}
    return getattr(client, method)(
        f"{P}{path}", data if data is not None else {}, HTTP_HOST=host(slug), **kwargs, **headers
    )


def make_key(client, staff, scopes, **over):
    r = call(
        client, "post", "/api-keys", staff, {"name": "Warehouse sync", "scopes": scopes, **over}
    )
    assert r.status_code == 201, r.json()
    return r.json()


def test_module_gate_and_key_management(client, shop, tenant_a, make_plan) -> None:
    staff = shop["staff"]
    assert call(client, "get", "/api-keys", staff).status_code == 404
    assert api(client, "get", "/products", auth="Bearer ck_x").status_code == 404
    assert client.get("/api/public/schema", HTTP_HOST=host("alpha")).status_code == 404
    enable(tenant_a, make_plan)

    scopes = call(client, "get", "/api-keys/scopes", staff).json()
    assert [s["scope"] for s in scopes] == [
        "catalog:read",
        "catalog:write",
        "orders:read",
        "orders:write",
        "inventory:read",
        "inventory:write",
        "customers:read",
    ]
    assert all(s["allowed"] for s in scopes)  # the owner holds every permission

    bad = call(client, "post", "/api-keys", staff, {"name": "", "scopes": ["orders:delete"]})
    assert bad.status_code == 400 and set(bad.json()["fields"]) == {"name", "scopes"}
    bad = call(
        client,
        "post",
        "/api-keys",
        staff,
        {"name": "x", "scopes": ["orders:read"], "expires_in_days": 0},
    )
    assert bad.status_code == 400 and "expires_in_days" in bad.json()["fields"]

    created = make_key(client, staff, ["orders:read", "catalog:read"], expires_in_days=30)
    full = created["key"]
    assert full.startswith(created["prefix"] + "_") and len(created["prefix"]) == 13
    assert created["scopes"] == ["catalog:read", "orders:read"]  # canonical order
    assert created["status"] == "active" and created["created_by"] == "owner@alpha.test"
    assert (
        29 <= (timezone.datetime.fromisoformat(created["expires_at"]) - timezone.now()).days <= 30
    )
    listed = call(client, "get", "/api-keys", staff).json()
    assert "key" not in listed[0] and listed[0]["prefix"] == created["prefix"]
    with tenant_context(tenant_a.tenant):
        assert full not in ApiKey.objects.get().secret_hash

    # The docs for this store's API are public while the module is on.
    schema = client.get("/api/public/schema?format=json", HTTP_HOST=host("alpha"))
    assert schema.status_code == 200
    paths = schema.json()["paths"]
    assert "/api/public/v1/products" in paths and "/api/v1/admin/orders" not in str(paths)
    assert client.get("/api/public/docs", HTTP_HOST=host("alpha")).status_code == 200


def test_keys_authenticate_and_scopes_limit_them(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    enable(tenant_a, make_plan)
    staff = shop["staff"]
    reader = make_key(client, staff, ["catalog:read"])["key"]

    assert api(client, "get", "/products").status_code == 401
    assert api(client, "get", "/products", reader[:-2] + "xx").status_code == 401
    assert api(client, "get", "/products", auth="Token abc").status_code == 401
    assert (
        api(client, "get", "/products", auth=bearer(staff)["HTTP_AUTHORIZATION"]).status_code == 401
    )

    r = api(client, "get", "/products", reader)
    assert r.status_code == 200, r.json()
    assert [p["name"] for p in r.json()["results"]] == ["Mug"]
    one = api(client, "get", f"/products/{shop['product']['id']}", reader).json()
    assert one["variants"][0]["sku"] == "MUG"

    body = {
        "name": "Bowl",
        "type": "simple",
        "fulfilment": "physical",
        "status": "draft",
        "variants": [{"sku": "BOWL", "price": "300"}],
    }
    denied = api(client, "post", "/products", reader, body)
    assert denied.status_code == 403 and "catalog:write" in denied.json()["detail"]
    assert api(client, "get", "/orders", reader).status_code == 403

    writer = make_key(client, staff, ["catalog:write", "catalog:read"], name="PIM")["key"]
    made = api(client, "post", "/products", writer, body)
    assert made.status_code == 201, made.json()
    pid = made.json()["id"]
    changed = api(
        client,
        "put",
        f"/products/{pid}",
        writer,
        {**body, "name": "Big bowl", "variants": made.json()["variants"]},
    )
    assert changed.status_code == 200 and changed.json()["name"] == "Big bowl", changed.json()
    # Same validation as the admin.
    bad = api(client, "post", "/products", writer, {**body, "variants": []})
    assert bad.status_code == 400

    with tenant_context(tenant_a.tenant):
        assert ApiKey.objects.get(name="PIM").last_used_at is not None


def test_orders_stock_and_customers(client, shop, tenant_a, make_plan, make_customer) -> None:
    enable(tenant_a, make_plan)
    staff = shop["staff"]
    key = make_key(
        client,
        staff,
        ["orders:read", "orders:write", "inventory:read", "inventory:write", "customers:read"],
    )["key"]
    buyer = customer(client, make_customer, tenant_a)
    add(client, buyer, shop["variant"], 1)
    order = checkout(client, buyer).json()["order"]
    oid = order["id"]

    listed = api(client, "get", "/orders", key).json()["results"]
    assert [o["number"] for o in listed] == [order["number"]]
    assert (
        api(client, "post", f"/orders/{oid}/status", key, {"status": "packed"}).json()["status"]
        == "packed"
    )
    # No money moves through the API: cancelling (which refunds) is refused.
    no = api(client, "post", f"/orders/{oid}/status", key, {"status": "cancelled"})
    assert no.status_code == 400 and "status" in no.json()["fields"]
    shipped = api(
        client,
        "post",
        f"/orders/{oid}/shipments",
        key,
        {"carrier": "Delhivery", "tracking_number": "DL9"},
    )
    assert shipped.status_code == 201 and shipped.json()["status"] == "shipped", shipped.json()
    sid = shipped.json()["shipments"][0]["id"]
    done = api(client, "patch", f"/orders/{oid}/shipments/{sid}", key, {"status": "delivered"})
    assert done.status_code == 200 and done.json()["status"] == "delivered"
    assert api(client, "post", f"/orders/{oid}/cancel", key).status_code in (404, 405)  # not routed

    levels = api(client, "get", "/stock", key)
    assert levels.status_code == 200, levels.json()
    adj = api(
        client,
        "post",
        "/stock/adjust",
        key,
        {
            "variant": shop["variant"],
            "location": shop["location"]["id"],
            "quantity_change": 3,
            "reason": "found",
        },
    )
    assert adj.status_code == 201, adj.json()

    people = api(client, "get", "/customers", key).json()["results"]
    assert [(c["email"], c["order_count"]) for c in people] == [("buyer@example.com", 1)]
    assert "password" not in str(people) and "mfa" not in str(people)


def test_keys_only_work_in_their_own_store_and_while_valid(
    client, shop, tenant_a, tenant_b, make_plan
) -> None:
    enable(tenant_a, make_plan)
    enable(tenant_b, make_plan, slug="bravo")
    staff = shop["staff"]
    created = make_key(client, staff, ["catalog:read"])
    key = created["key"]
    assert api(client, "get", "/products", key).status_code == 200
    assert api(client, "get", "/products", key, slug="bravo").status_code == 401

    # Revoked keys stop at once.
    r = call(client, "post", f"/api-keys/{created['id']}/revoke", staff)
    assert r.status_code == 200 and r.json()["status"] == "revoked"
    assert api(client, "get", "/products", key).status_code == 401

    # Expired keys stop too.
    other = make_key(client, staff, ["catalog:read"], name="Old")
    with tenant_context(tenant_a.tenant):
        ApiKey.objects.filter(pk=other["id"]).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
    assert api(client, "get", "/products", other["key"]).status_code == 401
    assert {k["name"]: k["status"] for k in call(client, "get", "/api-keys", staff).json()} == {
        "Warehouse sync": "revoked",
        "Old": "expired",
    }

    # A key acts as its creator: when they are deactivated, it stops working.
    third = make_key(client, staff, ["catalog:read"], name="Third")
    assert api(client, "get", "/products", third["key"]).status_code == 200
    with tenant_context(tenant_a.tenant):
        User.objects.filter(email="owner@alpha.test").update(status=User.Status.DISABLED)
    assert api(client, "get", "/products", third["key"]).status_code == 401


def test_rate_limit_per_key(client, shop, tenant_a, make_plan, monkeypatch) -> None:
    enable(tenant_a, make_plan)
    monkeypatch.setattr(ApiKeyRateThrottle, "THROTTLE_RATES", {"public_api": "3/min"})
    one = make_key(client, shop["staff"], ["catalog:read"])["key"]
    two = make_key(client, shop["staff"], ["catalog:read"], name="Second")["key"]
    codes = [api(client, "get", "/products", one).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    limited = api(client, "get", "/products", one)
    assert limited.status_code == 429 and int(limited["Retry-After"]) > 0
    assert api(client, "get", "/products", two).status_code == 200  # per key
