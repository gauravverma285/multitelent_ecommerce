"""Host resolution, tenant status gating, tenant creation."""

from __future__ import annotations

import pytest
from django.core.exceptions import ValidationError

from apps.modules.models import TenantModule
from apps.rbac.models import Role, UserRole
from apps.tenancy.models import Tenant, TenantDomain
from apps.tenancy.resolver import HostKind, normalize_host, resolve_host
from apps.tenancy.services import set_tenant_status
from core.tenant_context import rls_bypass, tenant_context

from .conftest import CONSOLE, host

pytestmark = pytest.mark.django_db
BOOTSTRAP = "/api/v1/store/bootstrap"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Alpha.Localhost:8080", "alpha.localhost"),
        ("alpha.localhost.", "alpha.localhost"),
        ("[::1]:80", None),
        ("bad_host.com", None),
        ("a..b.com", None),
        ("", None),
    ],
)
def test_normalize_host(raw: str, expected: str | None) -> None:
    assert normalize_host(raw) == expected


def test_unknown_host_is_404(client, tenant_a) -> None:
    r = client.get(BOOTSTRAP, HTTP_HOST="evil.example.com")
    assert r.status_code == 404 and r.json()["code"] == "unknown_host"


def test_console_host_resolves_to_platform(tenant_a) -> None:
    res = resolve_host(CONSOLE)
    assert res is not None and res.kind is HostKind.PLATFORM and res.tenant is None


def test_bootstrap_for_tenant_host(client, tenant_a) -> None:
    r = client.get(BOOTSTRAP, HTTP_HOST="ALPHA.localhost:3000")
    assert r.status_code == 200
    body = r.json()
    assert body["tenant"]["slug"] == "alpha"
    assert body["branding"]["store_name"] == "Alpha"
    assert body["modules"] == ["builder", "catalog", "core", "inventory", "orders"]
    assert r["Vary"] == "Host"


def test_bootstrap_not_served_on_console(client) -> None:
    assert client.get(BOOTSTRAP, HTTP_HOST=CONSOLE).status_code == 404


def test_client_supplied_tenant_header_is_ignored(client, tenant_a, tenant_b) -> None:
    r = client.get(BOOTSTRAP, HTTP_HOST=host("alpha"), HTTP_X_TENANT_ID=str(tenant_b.tenant.pk))
    assert r.json()["tenant"]["slug"] == "alpha"


def test_unverified_custom_domain_does_not_resolve(client, tenant_a) -> None:
    with rls_bypass():
        TenantDomain.objects.create(
            tenant=tenant_a.tenant, domain="shop.alpha-brand.com", kind=TenantDomain.Kind.CUSTOM
        )
    assert client.get(BOOTSTRAP, HTTP_HOST="shop.alpha-brand.com").status_code == 404
    with rls_bypass():
        TenantDomain.objects.filter(domain="shop.alpha-brand.com").update(
            verification_status=TenantDomain.Verification.VERIFIED
        )
    # .update() bypasses signals: negative cache expires on its own (30s) or is invalidated
    # by a model save; verify through save() as the Phase 2 verification flow will do.
    with rls_bypass():
        d = TenantDomain.objects.get(domain="shop.alpha-brand.com")
        d.save()
    r = client.get(BOOTSTRAP, HTTP_HOST="shop.alpha-brand.com")
    assert r.status_code == 200 and r.json()["tenant"]["slug"] == "alpha"


@pytest.mark.parametrize("status", [Tenant.Status.SUSPENDED, Tenant.Status.DEACTIVATED])
def test_inactive_tenant_is_blocked_immediately(client, tenant_a, status) -> None:
    assert client.get(BOOTSTRAP, HTTP_HOST=host("alpha")).status_code == 200  # warms cache
    set_tenant_status(tenant_a.tenant, status)
    r = client.get(BOOTSTRAP, HTTP_HOST=host("alpha"))
    assert r.status_code == 403 and r.json()["code"] == "tenant_unavailable"
    login = client.post(
        "/api/v1/admin/auth/login",
        {"email": "owner@alpha.test", "password": "x"},
        format="json",
        HTTP_HOST=host("alpha"),
    )
    assert login.status_code == 403


def test_pending_tenant_is_not_served(client, make_tenant) -> None:
    make_tenant("gamma", activate=False)
    assert client.get(BOOTSTRAP, HTTP_HOST=host("gamma")).status_code == 403


def test_health_endpoints_work_on_any_host(client) -> None:
    assert client.get("/healthz", HTTP_HOST="whatever.invalid").status_code == 200
    r = client.get("/readyz", HTTP_HOST="10.0.0.5")
    assert r.status_code == 200 and r.json()["checks"] == {"database": "ok", "cache": "ok"}


def test_create_tenant_bootstraps_everything(tenant_a) -> None:
    t = tenant_a.tenant
    assert t.is_active and tenant_a.primary_domain.domain == "alpha.localhost"
    with tenant_context(t):
        owner_role = Role.objects.get(slug="owner")
        assert owner_role.is_system
        assert UserRole.objects.filter(user=tenant_a.owner, role=owner_role).exists()
        assert set(TenantModule.objects.values_list("module__code", "enabled")) == {
            ("builder", True),
            ("catalog", True),
            ("core", True),
            ("inventory", True),
            ("orders", True),
            ("multivendor", False),
            ("pos", False),
            ("webhooks", False),
            ("couriers", False),
            ("whatsapp", False),
            ("loyalty", False),
            ("gift_cards", False),
            ("referrals", False),
            ("campaigns", False),
            ("comparison", False),
            ("public_api", False),
            ("ai", False),
        }


@pytest.mark.parametrize("slug", ["admin", "www", "a", "-bad-", "UPPER", "has_underscore"])
def test_invalid_or_reserved_slugs_rejected(make_tenant, slug) -> None:
    with pytest.raises(ValidationError):
        make_tenant(slug)


def test_forwarded_host_is_ignored_by_default(client, tenant_a, tenant_b) -> None:
    r = client.get(BOOTSTRAP, HTTP_HOST=host("alpha"), HTTP_X_FORWARDED_HOST=host("bravo"))
    assert r.json()["tenant"]["slug"] == "alpha"


def test_forwarded_host_used_only_when_explicitly_trusted(client, tenant_a, settings) -> None:
    settings.TRUST_X_FORWARDED_HOST = True
    r = client.get(
        BOOTSTRAP, HTTP_HOST="127.0.0.1:8000", HTTP_X_FORWARDED_HOST="alpha.localhost:3000"
    )
    assert r.json()["tenant"]["slug"] == "alpha"
