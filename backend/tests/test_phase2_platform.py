"""Phase 2: Super Admin APIs — tenants, domains, plans, subscriptions, settings, analytics."""

from __future__ import annotations

import re

import pytest
from django.core import mail

from apps.accounts.models import PrincipalType, User
from apps.audit.models import AuditLog
from apps.modules.services import enabled_module_codes
from apps.subscriptions.models import Subscription
from apps.tenancy import domains as domain_service
from apps.tenancy.models import Tenant
from core.tenant_context import platform_context, rls_bypass, tenant_context

from .conftest import CONSOLE, PASSWORD, bearer, host, login

pytestmark = pytest.mark.django_db
P = "/api/v1/platform"
A = "/api/v1/admin"


@pytest.fixture
def ptoken(client, platform_admin) -> str:
    r = login(client, prefix=P, host_name=CONSOLE, email="root@platform.test")
    assert r.status_code == 200, r.json()
    return r.json()["access_token"]


def pget(client, path, token, **params):
    return client.get(f"{P}{path}", params, HTTP_HOST=CONSOLE, **bearer(token))


def psend(client, method, path, token, data=None):
    return getattr(client, method)(
        f"{P}{path}", data or {}, format="json", HTTP_HOST=CONSOLE, **bearer(token)
    )


def staff_token(client, slug: str) -> str:
    return login(client, prefix=A, host_name=host(slug), email=f"owner@{slug}.test").json()[
        "access_token"
    ]


# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------
def test_platform_api_requires_platform_principal(client, tenant_a, ptoken) -> None:
    owner = staff_token(client, "alpha")
    # On a tenant host platform endpoints do not exist.
    assert client.get(f"{P}/tenants", HTTP_HOST=host("alpha"), **bearer(owner)).status_code == 404
    # On the console a tenant token is not a platform token.
    assert client.get(f"{P}/tenants", HTTP_HOST=CONSOLE, **bearer(owner)).status_code == 401
    assert client.get(f"{P}/tenants", HTTP_HOST=CONSOLE).status_code == 401
    assert pget(client, "/tenants", ptoken).status_code == 200


def test_platform_staff_without_role_is_forbidden(client, tenant_a) -> None:
    with platform_context():
        u = User(principal_type=PrincipalType.PLATFORM_STAFF, email="intern@platform.test")
        u.set_password(PASSWORD)
        u.save()
    token = login(client, prefix=P, host_name=CONSOLE, email="intern@platform.test").json()[
        "access_token"
    ]
    for path in ("/tenants", "/plans", "/settings", "/audit-logs", "/analytics/overview"):
        assert pget(client, path, token).status_code == 403, path


# ---------------------------------------------------------------------------
# Tenants
# ---------------------------------------------------------------------------
def test_list_search_and_filter_tenants(client, tenant_a, tenant_b, ptoken) -> None:
    body = pget(client, "/tenants", ptoken).json()
    assert body["count"] == 2
    assert {t["slug"] for t in body["results"]} == {"alpha", "bravo"}
    assert [t["slug"] for t in pget(client, "/tenants", ptoken, q="alp").json()["results"]] == [
        "alpha"
    ]
    assert pget(client, "/tenants", ptoken, status="suspended").json()["count"] == 0


def test_create_tenant_invites_owner(
    client, ptoken, make_plan, django_capture_on_commit_callbacks
) -> None:
    make_plan("starter", trial_days=14)
    with django_capture_on_commit_callbacks(execute=True):
        r = psend(
            client,
            "post",
            "/tenants",
            ptoken,
            {
                "slug": "acme",
                "name": "Acme Ltd",
                "owner_email": "Boss@Acme.test",
                "plan_code": "starter",
            },
        )
    assert r.status_code == 201, r.json()
    body = r.json()
    assert body["primary_domain"] == "acme.localhost"
    assert body["subscription"]["plan_code"] == "starter"
    assert body["subscription"]["status"] == "trialing"

    # The owner got an invitation link to the staff password page; no password was set.
    assert len(mail.outbox) == 1 and "invited" in mail.outbox[0].subject
    link = re.search(
        r"http://acme\.localhost/admin/reset-password\?token=(\S+)", mail.outbox[0].body
    )
    assert link
    assert (
        login(client, prefix=A, host_name=host("acme"), email="boss@acme.test").status_code == 401
    )
    r2 = client.post(
        f"{A}/auth/password/reset",
        {"token": link.group(1), "new_password": "Owner-Chosen-Pass-1"},
        format="json",
        HTTP_HOST=host("acme"),
    )
    assert r2.status_code == 204
    ok = login(
        client,
        prefix=A,
        host_name=host("acme"),
        email="boss@acme.test",
        password="Owner-Chosen-Pass-1",
    )
    assert ok.status_code == 200
    with rls_bypass():
        assert AuditLog.objects.filter(action="platform.tenant_created").exists()


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"slug": "admin", "name": "X", "owner_email": "a@b.co"}, "slug"),
        ({"slug": "Bad Slug", "name": "X", "owner_email": "a@b.co"}, "slug"),
        ({"slug": "fine", "name": "X", "owner_email": "a@b.co", "plan_code": "nope"}, "plan_code"),
    ],
)
def test_create_tenant_validation(client, ptoken, payload, field) -> None:
    r = psend(client, "post", "/tenants", ptoken, payload)
    assert r.status_code == 400 and field in r.json()["fields"], r.json()
    assert not Tenant.objects.filter(slug=payload["slug"]).exists()


def test_create_tenant_duplicate_slug(client, tenant_a, ptoken) -> None:
    r = psend(
        client, "post", "/tenants", ptoken, {"slug": "alpha", "name": "X", "owner_email": "x@y.co"}
    )
    assert r.status_code == 400 and "slug" in r.json()["fields"]


def test_update_tenant_profile(client, tenant_a, ptoken) -> None:
    tid = tenant_a.tenant.pk
    r = psend(
        client,
        "patch",
        f"/tenants/{tid}",
        ptoken,
        {"name": "Alpha Co", "timezone": "Europe/London"},
    )
    assert r.status_code == 200 and r.json()["name"] == "Alpha Co"
    bad = psend(client, "patch", f"/tenants/{tid}", ptoken, {"default_currency": "rupee"})
    assert bad.status_code == 400 and "default_currency" in bad.json()["fields"]
    bad_tz = psend(client, "patch", f"/tenants/{tid}", ptoken, {"timezone": "Mars/Base"})
    assert bad_tz.status_code == 400


def test_suspend_and_reactivate_tenant(client, tenant_a, ptoken) -> None:
    tid = tenant_a.tenant.pk
    r = psend(
        client,
        "post",
        f"/tenants/{tid}/status",
        ptoken,
        {"status": "suspended", "reason": "unpaid"},
    )
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    assert client.get("/api/v1/store/bootstrap", HTTP_HOST=host("alpha")).status_code == 403
    psend(client, "post", f"/tenants/{tid}/status", ptoken, {"status": "active"})
    assert client.get("/api/v1/store/bootstrap", HTTP_HOST=host("alpha")).status_code == 200
    with rls_bypass():
        entry = (
            AuditLog.objects.filter(action="platform.tenant_status_changed")
            .order_by("created_at")
            .first()
        )
    assert entry.changes == {"from": "active", "to": "suspended", "reason": "unpaid"}


def test_unknown_tenant_is_404(client, ptoken) -> None:
    assert pget(client, "/tenants/00000000-0000-7000-8000-000000000000", ptoken).status_code == 404


# ---------------------------------------------------------------------------
# Domains
# ---------------------------------------------------------------------------
def test_custom_domain_lifecycle(client, tenant_a, ptoken, monkeypatch) -> None:
    tid = tenant_a.tenant.pk
    r = psend(client, "post", f"/tenants/{tid}/domains", ptoken, {"domain": "Shop.Alpha-Brand.com"})
    assert r.status_code == 201, r.json()
    dom = r.json()
    assert dom["domain"] == "shop.alpha-brand.com" and dom["verification_status"] == "pending"
    record = dom["verification_record"]
    assert record["type"] == "TXT" and record["name"] == "_commerce-verify.shop.alpha-brand.com"
    # Not served before verification.
    assert (
        client.get("/api/v1/store/bootstrap", HTTP_HOST="shop.alpha-brand.com").status_code == 404
    )

    published: dict[str, list[str]] = {}
    monkeypatch.setattr(domain_service, "_dns_txt_lookup", lambda name: published.get(name, []))

    failed = psend(client, "post", f"/tenants/{tid}/domains/{dom['id']}/verify", ptoken).json()
    assert failed["verification_status"] == "failed"
    assert (
        psend(
            client, "post", f"/tenants/{tid}/domains/{dom['id']}/make-primary", ptoken
        ).status_code
        == 400
    )

    published[record["name"]] = [f'"{record["value"]}"']
    ok = psend(client, "post", f"/tenants/{tid}/domains/{dom['id']}/verify", ptoken).json()
    assert ok["verification_status"] == "verified" and ok["verification_record"] is None
    r = client.get("/api/v1/store/bootstrap", HTTP_HOST="shop.alpha-brand.com")
    assert r.status_code == 200 and r.json()["tenant"]["slug"] == "alpha"

    primary = psend(client, "post", f"/tenants/{tid}/domains/{dom['id']}/make-primary", ptoken)
    assert primary.status_code == 200 and primary.json()["is_primary"]
    listing = pget(client, f"/tenants/{tid}/domains", ptoken).json()
    assert [d["is_primary"] for d in listing] == [True, False]
    assert psend(client, "delete", f"/tenants/{tid}/domains/{dom['id']}", ptoken).status_code == 400

    sub = next(d for d in listing if d["kind"] == "subdomain")
    assert psend(client, "delete", f"/tenants/{tid}/domains/{sub['id']}", ptoken).status_code == 400
    psend(client, "post", f"/tenants/{tid}/domains/{sub['id']}/make-primary", ptoken)
    assert psend(client, "delete", f"/tenants/{tid}/domains/{dom['id']}", ptoken).status_code == 204
    assert (
        client.get("/api/v1/store/bootstrap", HTTP_HOST="shop.alpha-brand.com").status_code == 404
    )


@pytest.mark.parametrize(
    "domain", ["beta.localhost", "https://shop.com/x", "console.localhost", "not a domain"]
)
def test_invalid_custom_domains(client, tenant_a, ptoken, domain) -> None:
    r = psend(client, "post", f"/tenants/{tenant_a.tenant.pk}/domains", ptoken, {"domain": domain})
    assert r.status_code == 400


def test_domain_cannot_be_claimed_twice(client, tenant_a, tenant_b, ptoken) -> None:
    psend(client, "post", f"/tenants/{tenant_a.tenant.pk}/domains", ptoken, {"domain": "taken.com"})
    r = psend(
        client, "post", f"/tenants/{tenant_b.tenant.pk}/domains", ptoken, {"domain": "taken.com"}
    )
    assert r.status_code == 400 and "domain" in r.json()["fields"]


def test_domain_endpoints_are_scoped_to_the_tenant_in_the_url(
    client, tenant_a, tenant_b, ptoken
) -> None:
    dom = psend(
        client, "post", f"/tenants/{tenant_a.tenant.pk}/domains", ptoken, {"domain": "a.com"}
    ).json()
    r = psend(client, "post", f"/tenants/{tenant_b.tenant.pk}/domains/{dom['id']}/verify", ptoken)
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# Plans & subscriptions & entitlements
# ---------------------------------------------------------------------------
def test_plan_crud(client, tenant_a, ptoken) -> None:
    r = psend(
        client,
        "post",
        "/plans",
        ptoken,
        {
            "code": "pro",
            "name": "Pro",
            "price_minor": 99900,
            "currency": "INR",
            "interval": "month",
            "trial_days": 7,
            "max_staff": 5,
            "modules": ["multivendor", "core"],
        },
    )
    assert r.status_code == 201, r.json()
    plan = r.json()
    assert plan["modules"] == ["multivendor"]  # core is implicit
    assert (
        psend(
            client, "post", "/plans", ptoken, {"code": "x", "name": "X", "currency": "inr"}
        ).status_code
        == 400
    )
    patched = psend(client, "patch", f"/plans/{plan['id']}", ptoken, {"max_staff": 10})
    assert patched.json()["max_staff"] == 10

    psend(
        client, "post", f"/tenants/{tenant_a.tenant.pk}/subscription", ptoken, {"plan_code": "pro"}
    )
    listed = next(p for p in pget(client, "/plans", ptoken).json() if p["code"] == "pro")
    assert listed["active_subscriptions"] == 1
    assert psend(client, "delete", f"/plans/{plan['id']}", ptoken).status_code == 409
    unused = psend(client, "post", "/plans", ptoken, {"code": "temp", "name": "Temp"}).json()
    assert psend(client, "delete", f"/plans/{unused['id']}", ptoken).status_code == 204


def test_subscription_lifecycle_and_entitlements(client, tenant_a, ptoken, make_plan) -> None:
    make_plan("market", modules=("multivendor",), trial_days=14)
    make_plan("basic")
    tid = tenant_a.tenant.pk
    owner = staff_token(client, "alpha")

    assert pget(client, f"/tenants/{tid}/subscription", ptoken).status_code == 404
    first = psend(
        client, "post", f"/tenants/{tid}/subscription", ptoken, {"plan_code": "market"}
    ).json()
    assert first["status"] == "trialing" and first["trial_ends_at"]

    # Plan includes multivendor: the store owner may enable it.
    modules = client.get(f"{A}/modules", HTTP_HOST=host("alpha"), **bearer(owner)).json()
    mv = next(m for m in modules if m["code"] == "multivendor")
    assert mv["entitled"] and not mv["enabled"]
    on = client.patch(
        f"{A}/modules/multivendor",
        {"enabled": True},
        format="json",
        HTTP_HOST=host("alpha"),
        **bearer(owner),
    )
    assert on.status_code == 200
    with tenant_context(tenant_a.tenant):
        assert "multivendor" in enabled_module_codes()

    # Downgrade: the module is switched off immediately, and cannot be re-enabled.
    second = psend(
        client, "post", f"/tenants/{tid}/subscription", ptoken, {"plan_code": "basic"}
    ).json()
    assert second["status"] == "active"  # no second trial
    with tenant_context(tenant_a.tenant):
        assert "multivendor" not in enabled_module_codes()
    denied = client.patch(
        f"{A}/modules/multivendor",
        {"enabled": True},
        format="json",
        HTTP_HOST=host("alpha"),
        **bearer(owner),
    )
    assert denied.status_code == 403 and denied.json()["code"] == "module_not_in_plan"
    core_off = client.patch(
        f"{A}/modules/core",
        {"enabled": False},
        format="json",
        HTTP_HOST=host("alpha"),
        **bearer(owner),
    )
    assert core_off.status_code == 400
    with rls_bypass():
        statuses = sorted(
            Subscription.objects.filter(tenant=tenant_a.tenant).values_list("status", flat=True)
        )
    assert statuses == ["active", "cancelled"]

    cancelled = psend(
        client, "post", f"/tenants/{tid}/subscription/cancel", ptoken, {"at_period_end": True}
    )
    assert cancelled.json()["cancel_at_period_end"] is True

    mine = client.get(f"{A}/subscription", HTTP_HOST=host("alpha"), **bearer(owner)).json()
    assert mine["plan_code"] == "basic" and mine["cancel_at_period_end"] is True
    assert {u["resource"] for u in mine["usage"]} == {
        "staff",
        "customers",
        "products",
        "storage_mb",
    }


def test_subscriptions_are_tenant_isolated(tenant_a, tenant_b, make_plan) -> None:
    from apps.subscriptions.services import assign_plan

    assign_plan(tenant_a.tenant, make_plan("basic"))
    with tenant_context(tenant_b.tenant):
        assert not Subscription.objects.exists()
    with tenant_context(tenant_a.tenant):
        assert Subscription.objects.count() == 1


def test_usage_counts(client, tenant_a, ptoken, make_customer, make_plan) -> None:
    from apps.subscriptions.services import assign_plan

    assign_plan(tenant_a.tenant, make_plan("tiny", max_staff=0))
    make_customer(tenant_a)
    usage = {
        u["resource"]: u
        for u in pget(client, f"/tenants/{tenant_a.tenant.pk}/usage", ptoken).json()
    }
    assert usage["staff"] == {"resource": "staff", "used": 1, "limit": 0, "exceeded": True}
    assert usage["customers"]["used"] == 1


# ---------------------------------------------------------------------------
# Settings, modules catalog, analytics
# ---------------------------------------------------------------------------
def test_platform_settings(client, ptoken) -> None:
    items = {i["key"]: i for i in pget(client, "/settings", ptoken).json()}
    assert items["tenants.default_trial_days"]["value"] == 14
    r = psend(
        client,
        "patch",
        "/settings",
        ptoken,
        {"tenants.default_trial_days": 30, "support.email": "Help@Platform.test"},
    )
    assert r.status_code == 200
    values = {i["key"]: i["value"] for i in r.json()}
    assert (
        values["tenants.default_trial_days"] == 30
        and values["support.email"] == "help@platform.test"
    )
    bad = psend(
        client, "patch", "/settings", ptoken, {"tenants.default_trial_days": "lots", "nope": 1}
    )
    assert bad.status_code == 400 and set(bad.json()["fields"]) == {
        "tenants.default_trial_days",
        "nope",
    }


def test_module_catalog(client, ptoken) -> None:
    codes = [m["code"] for m in pget(client, "/modules", ptoken).json()]
    assert set(codes[:3]) == {"builder", "catalog", "core"} and "multivendor" in codes


def test_analytics_overview(client, tenant_a, tenant_b, ptoken, make_plan, make_customer) -> None:
    from apps.subscriptions.services import assign_plan

    assign_plan(tenant_a.tenant, make_plan("paid", price_minor=50000), with_trial=False)
    assign_plan(
        tenant_b.tenant, make_plan("yearly", price_minor=120000, interval="year"), with_trial=False
    )
    make_customer(tenant_a)
    data = pget(client, "/analytics/overview", ptoken).json()
    assert data["tenants_total"] == 2
    assert {r["key"]: r["count"] for r in data["tenants_by_status"]} == {"active": 2}
    assert sum(p["count"] for p in data["tenants_created_last_30_days"]) == 2
    users = {r["key"]: r["count"] for r in data["users_by_type"]}
    assert users["customer"] == 1 and users["tenant_staff"] == 2 and users["platform_staff"] == 1
    assert data["monthly_recurring_revenue_minor"] == {"INR": 50000 + 10000}
    assert data["open_support_tickets"] == 0


def test_platform_audit_browser(client, tenant_a, tenant_b, ptoken) -> None:
    psend(client, "post", f"/tenants/{tenant_a.tenant.pk}/status", ptoken, {"status": "suspended"})
    page = pget(client, "/audit-logs", ptoken, action="platform.*").json()
    actions = {e["action"] for e in page["results"]}
    assert "platform.tenant_status_changed" in actions
    assert all(a.startswith("platform.") for a in actions)
    tenant_only = pget(client, "/audit-logs", ptoken, tenant="bravo").json()["results"]
    assert tenant_only and all(e["tenant_id"] == str(tenant_b.tenant.pk) for e in tenant_only)
