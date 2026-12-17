"""Phase 13 step 1: integration accounts (keys entered per store or seller, encrypted, checked)."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.integrations import http, registry, services
from apps.integrations.models import IntegrationAccount, IntegrationCall
from apps.integrations.registry import FieldDef, ProviderDef
from apps.integrations.tasks import prune_integration_calls
from core.tenant_context import tenant_context

from .test_phase5_catalog import call, owner
from .test_phase8_orders import shop  # noqa: F401
from .test_phase9_marketplace import market, onboard, seller_call  # noqa: F401

pytestmark = pytest.mark.django_db

SECRET = "sk-very-secret-1234"


def _check(conn: services.Connection) -> str:
    """Like a real driver: one read call with the saved keys."""
    res = conn.request(
        "GET",
        f"https://api.example-courier.test/v1/me?token={conn.credentials['api_key']}",
        headers={"Authorization": f"Bearer {conn.credentials['api_key']}"},
    )
    if res.status == 401:
        raise services.IntegrationError("auth", "The provider rejected the API key.")
    return f"Signed in as {res.json()['name']}"


@pytest.fixture
def providers():
    courier = ProviderDef(
        code="testcourier",
        name="Test Courier",
        kind="courier",
        description="Courier used by the tests.",
        docs_url="https://docs.example-courier.test",
        check=_check,
        credentials=(
            FieldDef("username", "API user"),
            FieldDef("api_key", "API key", secret=True),
        ),
        settings=(
            FieldDef("pickup", "Pickup location", required=False),
            FieldDef(
                "speed",
                "Prefer",
                kind="choice",
                required=False,
                choices=(("cheapest", "Cheapest"), ("fastest", "Fastest")),
            ),
        ),
        modes=("test", "live"),
        sellers=True,
    )
    payouts = ProviderDef(
        code="testpayouts",
        name="Test Payouts",
        kind="payouts",
        description="Store-only provider.",
        docs_url="https://docs.example-payouts.test",
        check=_check,
        credentials=(FieldDef("api_key", "API key", secret=True),),
    )
    gated = ProviderDef(
        code="testgated",
        name="Gated",
        kind="messaging",
        description="Needs a module that is off.",
        docs_url="https://docs.example.test",
        check=_check,
        module="pos",
    )
    for p in (courier, payouts, gated):
        registry.register(p)
    yield
    for p in (courier, payouts, gated):
        registry.unregister(p.code)


@pytest.fixture
def network(monkeypatch):
    """Replaces the single network call; records what would have been sent."""
    sent: list[dict] = []
    answers: list[http.HttpResponse] = []

    def fake_send(method, url, *, headers, body, timeout):
        sent.append({"method": method, "url": url, "headers": headers, "body": body})
        return answers.pop(0) if answers else http.HttpResponse(200, b'{"name": "Alpha Store"}')

    monkeypatch.setattr(http, "send", fake_send)
    return {"sent": sent, "answers": answers}


def body(**over):
    return {
        "provider": "testcourier",
        "mode": "test",
        "label": "Main courier",
        "credentials": {"username": "ops@alpha.test", "api_key": SECRET},
        "settings": {"pickup": "Warehouse"},
        **over,
    }


def test_store_connects_tests_and_enables_an_account(client, tenant_a, providers, network):
    tok = owner(client)
    listed = call(client, "get", "/integrations/providers", tok)
    assert listed.status_code == 200
    codes = {p["code"] for p in listed.json()}
    assert {"testcourier", "testpayouts"} <= codes and "testgated" not in codes  # module off
    courier = next(p for p in listed.json() if p["code"] == "testcourier")
    assert [f["name"] for f in courier["credentials"]] == ["username", "api_key"]
    assert courier["credentials"][1]["secret"] is True

    bad = call(client, "post", "/integrations/accounts", tok, body(credentials={"username": ""}))
    assert bad.status_code == 400
    assert set(bad.json()["fields"]) == {"credentials.username", "credentials.api_key"}
    bad = call(client, "post", "/integrations/accounts", tok, body(settings={"speed": "x"}))
    assert bad.status_code == 400 and "settings.speed" in bad.json()["fields"]
    gated = call(client, "post", "/integrations/accounts", tok, body(provider="testgated"))
    assert gated.status_code == 400 and "provider" in gated.json()["fields"]

    r = call(client, "post", "/integrations/accounts", tok, body())
    assert r.status_code == 201, r.json()
    acc = r.json()
    assert acc["status"] == "draft" and acc["mode"] == "test" and acc["seller"] is None
    creds = {c["name"]: c for c in acc["credentials"]}
    assert creds["username"]["value"] == "ops@alpha.test"
    assert creds["api_key"] == {
        "name": "api_key",
        "label": "API key",
        "secret": True,
        "set": True,
        "value": "",
        "hint": "…1234",
    }
    assert SECRET not in r.content.decode()
    with tenant_context(tenant_a.tenant):
        stored = IntegrationAccount.objects.get(pk=acc["id"])
        assert SECRET not in stored.credentials_enc and stored.credentials_enc

    aid = acc["id"]
    early = call(client, "patch", f"/integrations/accounts/{aid}", tok, {"enabled": True})
    assert early.status_code == 409 and early.json()["code"] == "check_required"

    network["answers"].append(http.HttpResponse(401, b'{"message": "Invalid token"}'))
    failed = call(client, "post", f"/integrations/accounts/{aid}/test", tok)
    assert failed.status_code == 200
    assert failed.json()["last_check_ok"] is False
    assert failed.json()["last_check_message"] == "The provider rejected the API key."

    ok = call(client, "post", f"/integrations/accounts/{aid}/test", tok).json()
    assert ok["last_check_ok"] is True and ok["last_check_message"] == "Signed in as Alpha Store"
    assert network["sent"][-1]["headers"]["Authorization"] == f"Bearer {SECRET}"
    on = call(client, "patch", f"/integrations/accounts/{aid}", tok, {"enabled": True})
    assert on.status_code == 200 and on.json()["status"] == "active"

    # The call log keeps the path only: the token in the query string is not stored.
    calls = call(client, "get", f"/integrations/accounts/{aid}/calls", tok).json()
    assert [(c["method"], c["path"], c["status_code"], c["ok"]) for c in calls] == [
        ("GET", "/v1/me", 200, True),
        ("GET", "/v1/me", 401, False),
    ]
    assert SECRET not in str(calls)

    # Renaming or changing settings keeps it active; an empty secret keeps the saved one.
    r = call(
        client,
        "patch",
        f"/integrations/accounts/{aid}",
        tok,
        {"label": "Courier", "settings": {"speed": "fastest"}, "credentials": {"api_key": ""}},
    )
    assert r.status_code == 200 and r.json()["status"] == "active"
    assert r.json()["settings"] == {"pickup": "Warehouse", "speed": "fastest"}
    # New keys must be tested again before use.
    r = call(
        client,
        "patch",
        f"/integrations/accounts/{aid}",
        tok,
        {"credentials": {"api_key": "new-key-9876"}},
    )
    assert r.json()["status"] == "draft" and r.json()["last_check_ok"] is None
    assert {c["name"]: c["hint"] for c in r.json()["credentials"]}["api_key"] == "…9876"

    with tenant_context(tenant_a.tenant):
        assert services.usable_accounts("courier") == []
    call(client, "post", f"/integrations/accounts/{aid}/test", tok)
    call(client, "patch", f"/integrations/accounts/{aid}", tok, {"enabled": True})
    with tenant_context(tenant_a.tenant):
        assert [str(a.pk) for a in services.usable_accounts("courier")] == [aid]

    off = call(client, "patch", f"/integrations/accounts/{aid}", tok, {"enabled": False})
    assert off.json()["status"] == "disabled"
    assert call(client, "delete", f"/integrations/accounts/{aid}", tok).status_code == 204
    assert call(client, "get", f"/integrations/accounts/{aid}", tok).status_code == 404


def test_driver_errors_and_cached_tokens(client, tenant_a, providers, network):
    tok = owner(client)
    aid = call(client, "post", "/integrations/accounts", tok, body()).json()["id"]
    call(client, "post", f"/integrations/accounts/{aid}/test", tok)
    call(client, "patch", f"/integrations/accounts/{aid}", tok, {"enabled": True})

    with tenant_context(tenant_a.tenant):
        account = IntegrationAccount.objects.get(pk=aid)
        conn = services.connection(account)
        conn.set_cache("token", {"value": "login-token", "expires": "2030-01-01"})
        again = services.connection(IntegrationAccount.objects.get(pk=aid))
        assert again.cache("token") == {"value": "login-token", "expires": "2030-01-01"}
        # Cached values are never listed as credentials.
        assert "_token" not in str(services.public(account)["credentials"])

        # A driver that finds the keys rejected marks the account; a passing test restores it.
        services.mark_error(account, "Login failed: token expired.")
        account.refresh_from_db()
        assert account.status == "error" and account.last_check_ok is False
        assert services.usable_accounts("courier") == []

    restored = call(client, "post", f"/integrations/accounts/{aid}/test", tok).json()
    assert restored["status"] == "active"

    # New keys drop the cached login token, which belonged to the old ones.
    call(
        client,
        "patch",
        f"/integrations/accounts/{aid}",
        tok,
        {"credentials": {"api_key": "k2-abcdefgh"}},
    )
    with tenant_context(tenant_a.tenant):
        assert services.connection(IntegrationAccount.objects.get(pk=aid)).cache("token") is None

    # Unreachable providers are reported, not crashed on.
    def down(*a, **k):
        raise http.ProviderUnreachable("Could not reach the provider: timed out")

    http_send = http.send
    http.send = down
    try:
        r = call(client, "post", f"/integrations/accounts/{aid}/test", tok).json()
    finally:
        http.send = http_send
    assert r["last_check_ok"] is False and "timed out" in r["last_check_message"]


def test_only_https_endpoints_are_called() -> None:
    with pytest.raises(http.ProviderUnreachable):
        http.send("GET", "http://api.example.test/", headers={}, body=None, timeout=1)


def test_stores_cannot_see_each_others_accounts(client, tenant_a, tenant_b, providers, network):
    alpha, bravo = owner(client), owner(client, slug="bravo")
    aid = call(client, "post", "/integrations/accounts", alpha, body()).json()["id"]
    assert (
        call(client, "get", f"/integrations/accounts/{aid}", bravo, slug="bravo").status_code == 404
    )
    assert (
        call(client, "post", f"/integrations/accounts/{aid}/test", bravo, slug="bravo").status_code
        == 404
    )
    assert call(client, "get", "/integrations/accounts", bravo, slug="bravo").json() == []
    with tenant_context(tenant_b.tenant):
        assert IntegrationAccount.objects.count() == 0 and IntegrationCall.objects.count() == 0


def test_sellers_connect_their_own_accounts(client, market, tenant_a, providers, network):
    staff = market["staff"]
    one = onboard(client, staff, tenant_a)
    two = onboard(client, staff, tenant_a, name="Loom Works", email="loom@example.com")

    offered = seller_call(client, "get", "/integrations/providers", one["token"]).json()
    assert [p["code"] for p in offered] == ["testcourier"]  # store-only providers hidden
    denied = seller_call(
        client, "post", "/integrations/accounts", one["token"], body(provider="testpayouts")
    )
    assert denied.status_code == 400 and "provider" in denied.json()["fields"]

    r = seller_call(client, "post", "/integrations/accounts", one["token"], body())
    assert r.status_code == 201, r.json()
    aid = r.json()["id"]
    assert r.json()["seller"] == one["id"] and r.json()["seller_name"] == "Craft House"
    t = seller_call(client, "post", f"/integrations/accounts/{aid}/test", one["token"]).json()
    assert t["last_check_ok"] is True

    # Another seller cannot see or change it.
    assert seller_call(client, "get", "/integrations/accounts", two["token"]).json() == []
    assert (
        seller_call(client, "get", f"/integrations/accounts/{aid}", two["token"]).status_code == 404
    )
    assert (
        seller_call(
            client, "patch", f"/integrations/accounts/{aid}", two["token"], {"label": "x"}
        ).status_code
        == 404
    )

    # The store sees sellers' accounts (to help or disable them), separately from its own.
    mine = call(client, "post", "/integrations/accounts", staff, body(label="Store courier")).json()
    every = call(client, "get", "/integrations/accounts", staff).json()
    assert {a["id"] for a in every} == {aid, mine["id"]}
    store_only = call(client, "get", "/integrations/accounts?owner=store", staff).json()
    assert [a["id"] for a in store_only] == [mine["id"]]
    sellers = call(client, "get", "/integrations/accounts?owner=sellers", staff).json()
    assert [a["id"] for a in sellers] == [aid]
    with tenant_context(tenant_a.tenant):
        assert services.usable_accounts("courier") == []  # store accounts only, none active
    off = call(client, "patch", f"/integrations/accounts/{aid}", staff, {"enabled": False})
    assert off.json()["status"] == "disabled"

    # Seller tokens cannot reach the admin API.
    assert call(client, "get", "/integrations/accounts", one["token"]).status_code in (401, 403)


def test_old_call_logs_are_pruned_and_keys_rotate(client, tenant_a, providers, network):
    tok = owner(client)
    aid = call(client, "post", "/integrations/accounts", tok, body()).json()["id"]
    call(client, "post", f"/integrations/accounts/{aid}/test", tok)
    call(client, "post", f"/integrations/accounts/{aid}/test", tok)
    with tenant_context(tenant_a.tenant):
        old = IntegrationCall.objects.order_by("created_at").first()
        IntegrationCall.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=31)
        )
    assert prune_integration_calls() == 1
    with tenant_context(tenant_a.tenant):
        assert IntegrationCall.objects.count() == 1

    call_command("rotate_encryption_keys")  # includes integration keys; still readable after
    with tenant_context(tenant_a.tenant):
        conn = services.connection(IntegrationAccount.objects.get(pk=aid))
        assert conn.credentials["api_key"] == SECRET
