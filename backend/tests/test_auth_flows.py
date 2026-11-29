"""End-to-end authentication flows across realms and tenants."""

from __future__ import annotations

import re

import pytest
from django.core import mail

from apps.accounts.models import User
from apps.audit.models import AuditLog
from core.tenant_context import tenant_context

from .conftest import CONSOLE, PASSWORD, bearer, host, login

pytestmark = pytest.mark.django_db

ADMIN = "/api/v1/admin"
STORE = "/api/v1/store"
PLATFORM = "/api/v1/platform"


# ---------------------------------------------------------------------------
# Staff login + me
# ---------------------------------------------------------------------------
def test_staff_login_body_transport_and_me(client, tenant_a) -> None:
    r = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test")
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["token_type"] == "Bearer" and body["access_token"] and body["refresh_token"]
    assert r["Cache-Control"] == "no-store"

    me = client.get(f"{ADMIN}/auth/me", HTTP_HOST=host("alpha"), **bearer(body["access_token"]))
    assert me.status_code == 200
    data = me.json()
    assert data["user"]["email"] == "owner@alpha.test"
    assert data["tenant"]["slug"] == "alpha"
    assert "staff.user.view" in data["permissions"]
    assert not any(p.startswith("platform.") for p in data["permissions"])
    assert "core" in data["modules"] and "multivendor" not in data["modules"]


def test_cookie_transport_sets_httponly_cookies_and_enforces_csrf(client, tenant_a) -> None:
    r = login(
        client,
        prefix=ADMIN,
        host_name=host("alpha"),
        email="owner@alpha.test",
        transport="cookie",
    )
    assert r.status_code == 200
    assert "access_token" not in r.json()
    access = r.cookies["at_tenant_staff"]
    refresh = r.cookies["rt_tenant_staff"]
    assert access["httponly"] and refresh["httponly"]
    assert refresh["path"] == "/api/v1/admin/auth/"
    assert not r.cookies["csrf_token"]["httponly"]

    assert client.get(f"{ADMIN}/auth/me", HTTP_HOST=host("alpha")).status_code == 200
    # Unsafe method with cookie auth and no CSRF header -> rejected.
    denied = client.post(f"{ADMIN}/auth/logout-all", HTTP_HOST=host("alpha"))
    assert denied.status_code == 403 and denied.json()["code"] == "csrf_failed"
    ok = client.post(
        f"{ADMIN}/auth/logout-all",
        HTTP_HOST=host("alpha"),
        HTTP_X_CSRF_TOKEN=client.cookies["csrf_token"].value,
    )
    assert ok.status_code == 204


def test_invalid_credentials_are_generic_and_audited(client, tenant_a) -> None:
    wrong = login(
        client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test", password="nope"
    )
    missing = login(client, prefix=ADMIN, host_name=host("alpha"), email="ghost@alpha.test")
    assert wrong.status_code == missing.status_code == 401
    assert wrong.json()["code"] == missing.json()["code"] == "invalid_credentials"
    assert wrong.json()["detail"] == missing.json()["detail"]
    with tenant_context(tenant_a.tenant):
        assert AuditLog.objects.filter(action="auth.login_failed").count() == 2


def test_lockout_after_repeated_failures(client, tenant_a, settings) -> None:
    settings.LOGIN_LOCKOUT_THRESHOLD = 3
    for _ in range(3):
        login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test", password="x")
    r = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test")
    assert r.status_code == 429 and r.json()["code"] == "too_many_attempts"


def test_validation_error_format(client, tenant_a) -> None:
    r = client.post(f"{ADMIN}/auth/login", {"email": "bad"}, format="json", HTTP_HOST=host("alpha"))
    assert r.status_code == 400
    body = r.json()
    assert body["code"] == "validation_error"
    assert set(body["fields"]) == {"email", "password"}
    assert body["request_id"] == r["X-Request-ID"]


# ---------------------------------------------------------------------------
# Cross-tenant and cross-realm token use
# ---------------------------------------------------------------------------
def test_staff_token_rejected_on_other_tenant_host(client, tenant_a, tenant_b) -> None:
    token = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test").json()[
        "access_token"
    ]
    r = client.get(f"{ADMIN}/auth/me", HTTP_HOST=host("bravo"), **bearer(token))
    assert r.status_code == 401 and r.json()["code"] == "token_wrong_tenant"


def test_credentials_do_not_work_on_other_tenant(client, tenant_a, tenant_b) -> None:
    r = login(client, prefix=ADMIN, host_name=host("bravo"), email="owner@alpha.test")
    assert r.status_code == 401


def test_customer_token_rejected_by_admin_api(client, tenant_a, make_customer) -> None:
    make_customer(tenant_a)
    token = login(
        client, prefix=STORE, host_name=host("alpha"), email="shopper@example.com"
    ).json()["access_token"]
    r = client.get(f"{ADMIN}/auth/me", HTTP_HOST=host("alpha"), **bearer(token))
    assert r.status_code == 401


def test_staff_token_rejected_by_store_api(client, tenant_a) -> None:
    token = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test").json()[
        "access_token"
    ]
    r = client.get(f"{STORE}/auth/me", HTTP_HOST=host("alpha"), **bearer(token))
    assert r.status_code == 401


def test_staff_cannot_log_in_through_customer_realm(client, tenant_a) -> None:
    r = login(client, prefix=STORE, host_name=host("alpha"), email="owner@alpha.test")
    assert r.status_code == 401


def test_platform_login_and_host_separation(client, tenant_a, platform_admin) -> None:
    r = login(client, prefix=PLATFORM, host_name=CONSOLE, email="root@platform.test")
    assert r.status_code == 200
    token = r.json()["access_token"]
    me = client.get(f"{PLATFORM}/auth/me", HTTP_HOST=CONSOLE, **bearer(token))
    assert me.status_code == 200
    assert me.json()["tenant"] is None
    assert "platform.role.view" in me.json()["permissions"]

    # Platform endpoints do not exist on tenant hosts, tenant endpoints not on console.
    assert client.get(f"{PLATFORM}/auth/me", HTTP_HOST=host("alpha")).status_code == 404
    assert (
        login(client, prefix=ADMIN, host_name=CONSOLE, email="owner@alpha.test").status_code == 404
    )
    # A platform token is useless on a tenant host.
    r2 = client.get(f"{ADMIN}/auth/me", HTTP_HOST=host("alpha"), **bearer(token))
    assert r2.status_code == 401


def test_tampered_token_rejected(client, tenant_a) -> None:
    token = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test").json()[
        "access_token"
    ]
    head, payload, sig = token.split(".")
    forged = f"{head}.{payload}.{sig[:-4]}AAAA"
    r = client.get(f"{ADMIN}/auth/me", HTTP_HOST=host("alpha"), **bearer(forged))
    assert r.status_code == 401 and r.json()["code"] == "token_invalid"


# ---------------------------------------------------------------------------
# Refresh rotation, logout, revocation
# ---------------------------------------------------------------------------
def test_refresh_rotation_and_reuse_detection(client, tenant_a) -> None:
    first = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test").json()
    r1 = client.post(
        f"{ADMIN}/auth/refresh",
        {"refresh_token": first["refresh_token"]},
        format="json",
        HTTP_HOST=host("alpha"),
    )
    assert r1.status_code == 200
    second = r1.json()
    assert second["refresh_token"] != first["refresh_token"]

    # Re-using the rotated token revokes the whole family...
    reuse = client.post(
        f"{ADMIN}/auth/refresh",
        {"refresh_token": first["refresh_token"]},
        format="json",
        HTTP_HOST=host("alpha"),
    )
    assert reuse.status_code == 401 and reuse.json()["code"] == "refresh_revoked"
    # ...including the legitimate successor and its access token.
    r3 = client.post(
        f"{ADMIN}/auth/refresh",
        {"refresh_token": second["refresh_token"]},
        format="json",
        HTTP_HOST=host("alpha"),
    )
    assert r3.status_code == 401
    me = client.get(f"{ADMIN}/auth/me", HTTP_HOST=host("alpha"), **bearer(second["access_token"]))
    assert me.status_code == 401 and me.json()["code"] == "token_revoked"
    with tenant_context(tenant_a.tenant):
        assert AuditLog.objects.filter(action="auth.refresh_reuse_detected").exists()


def test_refresh_token_from_other_tenant_is_invalid(client, tenant_a, tenant_b) -> None:
    tokens = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test").json()
    r = client.post(
        f"{ADMIN}/auth/refresh",
        {"refresh_token": tokens["refresh_token"]},
        format="json",
        HTTP_HOST=host("bravo"),
    )
    assert r.status_code == 401 and r.json()["code"] == "refresh_invalid"


def test_cookie_refresh_requires_csrf(client, tenant_a) -> None:
    login(
        client,
        prefix=ADMIN,
        host_name=host("alpha"),
        email="owner@alpha.test",
        transport="cookie",
    )
    assert client.post(f"{ADMIN}/auth/refresh", HTTP_HOST=host("alpha")).status_code == 403
    r = client.post(
        f"{ADMIN}/auth/refresh",
        HTTP_HOST=host("alpha"),
        HTTP_X_CSRF_TOKEN=client.cookies["csrf_token"].value,
    )
    assert r.status_code == 200
    assert "rt_tenant_staff" in r.cookies


def test_logout_revokes_access_immediately(client, tenant_a) -> None:
    tokens = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test").json()
    out = client.post(
        f"{ADMIN}/auth/logout",
        {"refresh_token": tokens["refresh_token"]},
        format="json",
        HTTP_HOST=host("alpha"),
    )
    assert out.status_code == 204
    me = client.get(f"{ADMIN}/auth/me", HTTP_HOST=host("alpha"), **bearer(tokens["access_token"]))
    assert me.status_code == 401 and me.json()["code"] == "token_revoked"


def test_logout_all_invalidates_every_session(client, tenant_a) -> None:
    a = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test").json()
    b = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test").json()
    r = client.post(
        f"{ADMIN}/auth/logout-all", HTTP_HOST=host("alpha"), **bearer(a["access_token"])
    )
    assert r.status_code == 204
    for tokens in (a, b):
        assert (
            client.get(
                f"{ADMIN}/auth/me", HTTP_HOST=host("alpha"), **bearer(tokens["access_token"])
            ).status_code
            == 401
        )
        assert (
            client.post(
                f"{ADMIN}/auth/refresh",
                {"refresh_token": tokens["refresh_token"]},
                format="json",
                HTTP_HOST=host("alpha"),
            ).status_code
            == 401
        )


def test_password_change_revokes_sessions(client, tenant_a) -> None:
    tokens = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test").json()
    weak = client.post(
        f"{ADMIN}/auth/password/change",
        {"current_password": PASSWORD, "new_password": "123"},
        format="json",
        HTTP_HOST=host("alpha"),
        **bearer(tokens["access_token"]),
    )
    assert weak.status_code == 400 and "new_password" in weak.json()["fields"]
    r = client.post(
        f"{ADMIN}/auth/password/change",
        {"current_password": PASSWORD, "new_password": "An0ther-Strong-Pass"},
        format="json",
        HTTP_HOST=host("alpha"),
        **bearer(tokens["access_token"]),
    )
    assert r.status_code == 204
    assert (
        client.get(
            f"{ADMIN}/auth/me", HTTP_HOST=host("alpha"), **bearer(tokens["access_token"])
        ).status_code
        == 401
    )
    assert (
        login(
            client,
            prefix=ADMIN,
            host_name=host("alpha"),
            email="owner@alpha.test",
            password="An0ther-Strong-Pass",
        ).status_code
        == 200
    )


def test_disabled_user_is_locked_out(client, tenant_a) -> None:
    tokens = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test").json()
    with tenant_context(tenant_a.tenant):
        User.objects.filter(email="owner@alpha.test").update(status=User.Status.DISABLED)
    me = client.get(f"{ADMIN}/auth/me", HTTP_HOST=host("alpha"), **bearer(tokens["access_token"]))
    assert me.status_code == 401 and me.json()["code"] == "account_disabled"
    r = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test")
    assert r.status_code == 403 and r.json()["code"] == "account_disabled"


# ---------------------------------------------------------------------------
# Customers
# ---------------------------------------------------------------------------
def _register(client, slug: str, email: str = "new@example.com", password: str = PASSWORD):
    return client.post(
        f"{STORE}/auth/register",
        {"email": email, "password": password, "first_name": "Asha", "token_transport": "body"},
        format="json",
        HTTP_HOST=host(slug),
    )


def _token_from_mail(index: int = -1) -> str:
    match = re.search(r"token=([A-Za-z0-9_-]+)", mail.outbox[index].body)
    assert match, mail.outbox[index].body
    return match.group(1)


def test_customer_registration_and_email_verification(
    client, tenant_a, django_capture_on_commit_callbacks
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        r = _register(client, "alpha")
    assert r.status_code == 201, r.json()
    assert r.json()["user"]["email_verified"] is False
    assert len(mail.outbox) == 1
    assert "http://alpha.localhost/verify-email?token=" in mail.outbox[0].body

    v = client.post(
        f"{STORE}/auth/verify-email",
        {"token": _token_from_mail()},
        format="json",
        HTTP_HOST=host("alpha"),
    )
    assert v.status_code == 204
    me = client.get(f"{STORE}/auth/me", HTTP_HOST=host("alpha"), **bearer(r.json()["access_token"]))
    assert me.json()["user"]["email_verified"] is True
    assert me.json()["permissions"] == []


def test_verification_token_is_tenant_bound(
    client, tenant_a, tenant_b, django_capture_on_commit_callbacks
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        _register(client, "alpha")
    r = client.post(
        f"{STORE}/auth/verify-email",
        {"token": _token_from_mail()},
        format="json",
        HTTP_HOST=host("bravo"),
    )
    assert r.status_code == 400 and r.json()["code"] == "token_invalid"


def test_duplicate_registration_conflicts_but_other_tenant_is_independent(
    client, tenant_a, tenant_b
) -> None:
    assert _register(client, "alpha").status_code == 201
    dup = _register(client, "alpha")
    assert dup.status_code == 409 and dup.json()["code"] == "email_taken"
    assert _register(client, "bravo").status_code == 201


def test_weak_password_rejected_on_register(client, tenant_a) -> None:
    r = _register(client, "alpha", password="password")
    assert r.status_code == 400 and "password" in r.json()["fields"]


def test_password_reset_flow(client, tenant_a, make_customer, django_capture_on_commit_callbacks):
    make_customer(tenant_a)
    with django_capture_on_commit_callbacks(execute=True):
        unknown = client.post(
            f"{STORE}/auth/password/forgot",
            {"email": "nobody@example.com"},
            format="json",
            HTTP_HOST=host("alpha"),
        )
    assert unknown.status_code == 202 and len(mail.outbox) == 0

    with django_capture_on_commit_callbacks(execute=True):
        known = client.post(
            f"{STORE}/auth/password/forgot",
            {"email": "SHOPPER@example.com"},
            format="json",
            HTTP_HOST=host("alpha"),
        )
    assert known.status_code == 202 and len(mail.outbox) == 1
    token = _token_from_mail()

    weak = client.post(
        f"{STORE}/auth/password/reset",
        {"token": token, "new_password": "short"},
        format="json",
        HTTP_HOST=host("alpha"),
    )
    assert weak.status_code == 400
    ok = client.post(
        f"{STORE}/auth/password/reset",
        {"token": token, "new_password": "Brand-New-Pass-42"},
        format="json",
        HTTP_HOST=host("alpha"),
    )
    assert ok.status_code == 204
    again = client.post(
        f"{STORE}/auth/password/reset",
        {"token": token, "new_password": "Brand-New-Pass-43"},
        format="json",
        HTTP_HOST=host("alpha"),
    )
    assert again.status_code == 400
    assert (
        login(
            client, prefix=STORE, host_name=host("alpha"), email="shopper@example.com"
        ).status_code
        == 401
    )
    assert (
        login(
            client,
            prefix=STORE,
            host_name=host("alpha"),
            email="shopper@example.com",
            password="Brand-New-Pass-42",
        ).status_code
        == 200
    )
