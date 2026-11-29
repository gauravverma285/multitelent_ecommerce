"""Phase 2: support tickets, announcements, tenant audit log, staff password reset, platform MFA."""

from __future__ import annotations

import re
from datetime import timedelta

import pyotp
import pytest
from django.core import mail
from django.core.cache import cache
from django.utils import timezone

from apps.platform_ops.services import update_settings
from core.tenant_context import platform_context

from .conftest import CONSOLE, PASSWORD, bearer, host, login
from .test_phase2_platform import P, pget, psend, staff_token

pytestmark = pytest.mark.django_db
A = "/api/v1/admin"


@pytest.fixture
def ptoken(client, platform_admin) -> str:
    return login(client, prefix=P, host_name=CONSOLE, email="root@platform.test").json()[
        "access_token"
    ]


def aget(client, slug, path, token, **params):
    return client.get(f"{A}{path}", params, HTTP_HOST=host(slug), **bearer(token))


def asend(client, method, slug, path, token, data=None):
    return getattr(client, method)(
        f"{A}{path}", data or {}, format="json", HTTP_HOST=host(slug), **bearer(token)
    )


# ---------------------------------------------------------------------------
# Support
# ---------------------------------------------------------------------------
def test_support_ticket_flow_and_isolation(client, tenant_a, tenant_b, ptoken) -> None:
    alpha = staff_token(client, "alpha")
    bravo = staff_token(client, "bravo")

    created = asend(
        client,
        "post",
        "alpha",
        "/support/tickets",
        alpha,
        {
            "subject": "Payments not showing",
            "body": "Since yesterday.",
            "priority": "high",
        },
    )
    assert created.status_code == 201, created.json()
    ticket = created.json()
    assert ticket["status"] == "open" and len(ticket["messages"]) == 1

    # Another store sees nothing and cannot open it by id.
    assert aget(client, "bravo", "/support/tickets", bravo).json()["count"] == 0
    assert aget(client, "bravo", f"/support/tickets/{ticket['id']}", bravo).status_code == 404
    assert (
        asend(
            client,
            "post",
            "bravo",
            f"/support/tickets/{ticket['id']}/messages",
            bravo,
            {"body": "hi"},
        ).status_code
        == 404
    )

    # Platform sees all tickets, with the tenant slug.
    queue = pget(client, "/support/tickets", ptoken).json()["results"]
    assert [(t["tenant_slug"], t["subject"]) for t in queue] == [("alpha", "Payments not showing")]

    note = psend(
        client,
        "post",
        f"/support/tickets/{ticket['id']}/messages",
        ptoken,
        {"body": "Check gateway logs", "is_internal": True},
    )
    assert note.status_code == 201
    reply = psend(
        client,
        "post",
        f"/support/tickets/{ticket['id']}/messages",
        ptoken,
        {"body": "We are looking into it."},
    )
    assert reply.json()["side"] == "platform"

    seen = aget(client, "alpha", f"/support/tickets/{ticket['id']}", alpha).json()
    assert seen["status"] == "pending"
    assert [m["body"] for m in seen["messages"]] == ["Since yesterday.", "We are looking into it."]
    platform_view = pget(client, f"/support/tickets/{ticket['id']}", ptoken).json()
    assert any(m["is_internal"] for m in platform_view["messages"])

    asend(
        client,
        "post",
        "alpha",
        f"/support/tickets/{ticket['id']}/messages",
        alpha,
        {"body": "Thanks"},
    )
    assert (
        aget(client, "alpha", f"/support/tickets/{ticket['id']}", alpha).json()["status"] == "open"
    )

    closed = psend(
        client, "patch", f"/support/tickets/{ticket['id']}", ptoken, {"status": "closed"}
    )
    assert closed.json()["status"] == "closed"
    late = asend(
        client, "post", "alpha", f"/support/tickets/{ticket['id']}/messages", alpha, {"body": "?"}
    )
    assert late.status_code == 409


def test_tenant_cannot_write_internal_notes(client, tenant_a) -> None:
    alpha = staff_token(client, "alpha")
    t = asend(
        client, "post", "alpha", "/support/tickets", alpha, {"subject": "S", "body": "B"}
    ).json()
    r = asend(
        client,
        "post",
        "alpha",
        f"/support/tickets/{t['id']}/messages",
        alpha,
        {"body": "secret", "is_internal": True},
    )
    assert r.status_code == 201
    msgs = aget(client, "alpha", f"/support/tickets/{t['id']}", alpha).json()["messages"]
    assert all(not m["is_internal"] for m in msgs)  # flag ignored for store users


# ---------------------------------------------------------------------------
# Announcements
# ---------------------------------------------------------------------------
def test_announcements_audience_and_window(client, tenant_a, tenant_b, ptoken, make_plan) -> None:
    from apps.subscriptions.services import assign_plan

    assign_plan(tenant_a.tenant, make_plan("pro"))
    now = timezone.now()
    bad = psend(
        client,
        "post",
        "/announcements",
        ptoken,
        {
            "title": "x",
            "body": "y",
            "audience": "plans",
            "starts_at": now.isoformat(),
        },
    )
    assert bad.status_code == 400 and "plans" in bad.json()["fields"]

    everyone = psend(
        client,
        "post",
        "/announcements",
        ptoken,
        {
            "title": "Maintenance",
            "body": "Sunday 2am",
            "severity": "warning",
            "starts_at": (now - timedelta(minutes=1)).isoformat(),
        },
    ).json()
    pro_only = psend(
        client,
        "post",
        "/announcements",
        ptoken,
        {
            "title": "Pro feature",
            "body": "New",
            "severity": "critical",
            "audience": "plans",
            "plans": ["pro"],
            "starts_at": (now - timedelta(minutes=1)).isoformat(),
        },
    ).json()
    future = psend(
        client,
        "post",
        "/announcements",
        ptoken,
        {
            "title": "Later",
            "body": "Soon",
            "starts_at": (now + timedelta(days=1)).isoformat(),
        },
    ).json()

    alpha = staff_token(client, "alpha")
    assert aget(client, "alpha", "/announcements", alpha).json() == []  # nothing published yet
    for a in (everyone, pro_only, future):
        assert psend(client, "post", f"/announcements/{a['id']}/publish", ptoken).status_code == 200

    alpha_titles = [a["title"] for a in aget(client, "alpha", "/announcements", alpha).json()]
    assert alpha_titles == ["Pro feature", "Maintenance"]  # critical first, future hidden
    bravo = staff_token(client, "bravo")
    assert [a["title"] for a in aget(client, "bravo", "/announcements", bravo).json()] == [
        "Maintenance"
    ]

    psend(client, "post", f"/announcements/{everyone['id']}/unpublish", ptoken)
    assert aget(client, "bravo", "/announcements", bravo).json() == []
    window = psend(
        client,
        "patch",
        f"/announcements/{future['id']}",
        ptoken,
        {"ends_at": (now - timedelta(days=1)).isoformat()},
    )
    assert window.status_code == 400


# ---------------------------------------------------------------------------
# Tenant audit log
# ---------------------------------------------------------------------------
def test_tenant_audit_log_is_scoped(client, tenant_a, tenant_b) -> None:
    alpha = staff_token(client, "alpha")
    staff_token(client, "bravo")
    entries = aget(client, "alpha", "/audit-logs", alpha).json()["results"]
    assert entries and {e["action"] for e in entries} >= {"auth.login", "tenant.created"}
    logins = aget(client, "alpha", "/audit-logs", alpha, action="auth.*").json()["results"]
    assert all(e["action"].startswith("auth.") for e in logins)
    # bravo's login is not visible to alpha
    assert len([e for e in logins if e["action"] == "auth.login"]) == 1


def test_customer_cannot_use_admin_endpoints(client, tenant_a, make_customer) -> None:
    make_customer(tenant_a)
    token = login(
        client, prefix="/api/v1/store", host_name=host("alpha"), email="shopper@example.com"
    ).json()["access_token"]
    for path in ("/subscription", "/modules", "/support/tickets", "/audit-logs"):
        assert aget(client, "alpha", path, token).status_code == 401, path


# ---------------------------------------------------------------------------
# Staff password reset
# ---------------------------------------------------------------------------
def test_staff_password_reset(client, tenant_a, django_capture_on_commit_callbacks) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(
            f"{A}/auth/password/forgot",
            {"email": "owner@alpha.test"},
            format="json",
            HTTP_HOST=host("alpha"),
        )
    assert r.status_code == 202
    token = re.search(r"/admin/reset-password\?token=(\S+)", mail.outbox[0].body).group(1)
    ok = client.post(
        f"{A}/auth/password/reset",
        {"token": token, "new_password": "Brand-New-Staff-9"},
        format="json",
        HTTP_HOST=host("alpha"),
    )
    assert ok.status_code == 204
    assert (
        login(
            client,
            prefix=A,
            host_name=host("alpha"),
            email="owner@alpha.test",
            password="Brand-New-Staff-9",
        ).status_code
        == 200
    )


# ---------------------------------------------------------------------------
# Platform MFA
# ---------------------------------------------------------------------------
def anon(client, path, data):
    """POST without any Authorization header (mid sign-in clients have no access token)."""
    return client.post(f"{P}{path}", data, format="json", HTTP_HOST=CONSOLE)


def _enroll(client, token: str) -> tuple[str, list[str]]:
    start = psend(client, "post", "/auth/mfa/enroll/start", token)
    assert start.status_code == 200, start.json()
    secret = start.json()["secret"]
    assert start.json()["otpauth_uri"].startswith("otpauth://totp/")
    confirm = psend(
        client, "post", "/auth/mfa/enroll/confirm", token, {"code": pyotp.TOTP(secret).now()}
    )
    assert confirm.status_code == 200, confirm.json()
    return secret, confirm.json()["recovery_codes"]


def _mfa_login(client) -> dict:
    r = login(client, prefix=P, host_name=CONSOLE, email="root@platform.test")
    assert r.status_code == 200
    return r.json()


def test_mfa_enrolment_and_login(client, ptoken) -> None:
    secret, codes = _enroll(client, ptoken)
    assert len(codes) == 10
    assert pget(client, "/auth/me", ptoken).json()["user"]["mfa_enabled"] is True

    challenge = _mfa_login(client)
    assert challenge["mfa_required"] is True and "access_token" not in challenge
    cache.clear()  # the enrolment code is still inside the replay window
    code = pyotp.TOTP(secret).now()
    r = anon(
        client,
        "/auth/mfa/verify",
        {
            "mfa_token": challenge["mfa_token"],
            "code": code,
            "token_transport": "body",
        },
    )
    assert r.status_code == 200, r.json()
    assert r.json()["access_token"]

    # The same mfa_token cannot be used twice, and the same code cannot be replayed.
    again = anon(
        client,
        "/auth/mfa/verify",
        {
            "mfa_token": challenge["mfa_token"],
            "code": code,
            "token_transport": "body",
        },
    )
    assert again.status_code == 401
    replay = anon(
        client,
        "/auth/mfa/verify",
        {
            "mfa_token": _mfa_login(client)["mfa_token"],
            "code": code,
            "token_transport": "body",
        },
    )
    assert replay.status_code == 400 and replay.json()["code"] == "mfa_code_invalid"

    # A recovery code works exactly once.
    rc = anon(
        client,
        "/auth/mfa/verify",
        {
            "mfa_token": _mfa_login(client)["mfa_token"],
            "code": codes[0].upper(),
            "token_transport": "body",
        },
    )
    assert rc.status_code == 200
    rc_again = anon(
        client,
        "/auth/mfa/verify",
        {
            "mfa_token": _mfa_login(client)["mfa_token"],
            "code": codes[0],
            "token_transport": "body",
        },
    )
    assert rc_again.status_code == 400


def test_mfa_lockout(client, ptoken) -> None:
    _enroll(client, ptoken)
    mfa_token = _mfa_login(client)["mfa_token"]
    for _ in range(5):
        anon(client, "/auth/mfa/verify", {"mfa_token": mfa_token, "code": "000000"})
    r = anon(client, "/auth/mfa/verify", {"mfa_token": mfa_token, "code": "000000"})
    assert r.status_code == 429


def test_mfa_token_cannot_be_used_as_access_token(client, ptoken) -> None:
    _enroll(client, ptoken)
    mfa_token = _mfa_login(client)["mfa_token"]
    assert pget(client, "/auth/me", mfa_token).status_code == 401
    wrong_purpose = anon(client, "/auth/mfa/enroll/start", {"mfa_token": mfa_token})
    assert wrong_purpose.status_code == 401 and wrong_purpose.json()["code"] == "mfa_token_invalid"


def test_mandatory_mfa_forces_enrolment_at_login(client, platform_admin) -> None:
    with platform_context():
        update_settings({"security.platform_mfa_required": True})
    challenge = _mfa_login(client)
    assert challenge["mfa_enrollment_required"] is True and "access_token" not in challenge
    token = challenge["mfa_token"]
    start = anon(client, "/auth/mfa/enroll/start", {"mfa_token": token}).json()
    confirm = anon(
        client,
        "/auth/mfa/enroll/confirm",
        {
            "mfa_token": token,
            "code": pyotp.TOTP(start["secret"]).now(),
            "token_transport": "body",
        },
    )
    assert confirm.status_code == 200, confirm.json()
    body = confirm.json()
    assert body["access_token"] and len(body["recovery_codes"]) == 10
    # Disabling is refused while MFA is mandatory.
    cache.clear()
    r = psend(
        client,
        "post",
        "/auth/mfa/disable",
        body["access_token"],
        {
            "password": PASSWORD,
            "code": pyotp.TOTP(start["secret"]).now(),
        },
    )
    assert r.status_code == 409


def test_mfa_disable(client, ptoken) -> None:
    secret, _ = _enroll(client, ptoken)
    cache.clear()
    wrong = psend(
        client, "post", "/auth/mfa/disable", ptoken, {"password": "nope", "code": "123456"}
    )
    assert wrong.status_code == 400
    r = psend(
        client,
        "post",
        "/auth/mfa/disable",
        ptoken,
        {
            "password": PASSWORD,
            "code": pyotp.TOTP(secret).now(),
        },
    )
    assert r.status_code == 204
    # Other sessions ended; signing in again needs no second factor.
    assert pget(client, "/auth/me", ptoken).status_code == 401
    assert (
        "access_token"
        in login(client, prefix=P, host_name=CONSOLE, email="root@platform.test").json()
    )


def test_secrets_are_encrypted_at_rest(client, ptoken, platform_admin) -> None:
    secret, _ = _enroll(client, ptoken)
    with platform_context():
        platform_admin.refresh_from_db()
    assert platform_admin.mfa_secret and secret not in platform_admin.mfa_secret
