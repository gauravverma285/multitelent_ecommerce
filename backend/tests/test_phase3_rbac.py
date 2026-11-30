"""Phase 3: dynamic RBAC and staff management, with escalation and lock-out attacks."""

from __future__ import annotations

import re

import pytest
from django.core import mail

from apps.accounts.models import PrincipalType, User
from apps.rbac import governance
from apps.rbac.models import Permission, Role, RolePermission, UserRole
from apps.rbac.selectors import effective_permissions, scope_queryset
from core.tenant_context import platform_context, rls_bypass, tenant_context

from .conftest import CONSOLE, PASSWORD, bearer, host, login

pytestmark = pytest.mark.django_db
A = "/api/v1/admin"
P = "/api/v1/platform"


def owner_token(client, slug="alpha") -> str:
    return login(client, prefix=A, host_name=host(slug), email=f"owner@{slug}.test").json()[
        "access_token"
    ]


def api(client, method, path, token, data=None, slug="alpha"):
    kwargs = {"format": "json"} if method != "get" else {}
    return getattr(client, method)(
        f"{A}{path}",
        data if data is not None else {},
        HTTP_HOST=host(slug),
        **kwargs,
        **bearer(token),
    )


def make_staff(tenant, email, *, grants: dict[str, str] | None = None, password=PASSWORD) -> User:
    """A staff member with a custom role holding exactly ``grants``."""
    with tenant_context(tenant):
        user = User(principal_type=PrincipalType.TENANT_STAFF, email=email)
        user.set_password(password)
        user.save()
        if grants:
            role = Role.objects.create(name=f"role-{email}", slug=f"role-{email.split('@')[0]}")
            for code, scope in grants.items():
                RolePermission.objects.create(
                    role=role, permission=Permission.objects.get(code=code), data_scope=scope
                )
            UserRole.objects.create(user=user, role=role)
    return user


def token_for(client, email, slug="alpha") -> str:
    r = login(client, prefix=A, host_name=host(slug), email=email)
    assert r.status_code == 200, r.json()
    return r.json()["access_token"]


# ---------------------------------------------------------------------------
# Catalog & roles
# ---------------------------------------------------------------------------
def test_permission_catalog_is_tenant_level_only(client, tenant_a) -> None:
    codes = {p["code"] for p in api(client, "get", "/permissions", owner_token(client)).json()}
    assert "staff.user.view" in codes and not any(c.startswith("platform.") for c in codes)


def test_role_crud(client, tenant_a) -> None:
    token = owner_token(client)
    r = api(
        client,
        "post",
        "/roles",
        token,
        {
            "name": "Support Agent",
            "description": "Handles tickets",
            "grants": [
                {"code": "support.ticket.view", "data_scope": "all"},
                {"code": "staff.user.view", "data_scope": "team"},
            ],
        },
    )
    assert r.status_code == 201, r.json()
    role = r.json()
    assert role["slug"] == "support-agent" and len(role["grants"]) == 2
    dup = api(client, "post", "/roles", token, {"name": "Support Agent"}).json()
    assert dup["slug"] == "support-agent-2"

    upd = api(
        client,
        "patch",
        f"/roles/{role['id']}",
        token,
        {"grants": [{"code": "support.ticket.view"}]},
    )
    assert [g["code"] for g in upd.json()["grants"]] == ["support.ticket.view"]
    assert api(client, "delete", f"/roles/{role['id']}", token).status_code == 204

    bad = api(
        client, "post", "/roles", token, {"name": "X", "grants": [{"code": "platform.role.view"}]}
    )
    assert bad.status_code == 400 and bad.json()["code"] == "unknown_permission"


def test_system_role_is_immutable(client, tenant_a) -> None:
    token = owner_token(client)
    owner_role = next(r for r in api(client, "get", "/roles", token).json() if r["is_system"])
    assert (
        api(client, "patch", f"/roles/{owner_role['id']}", token, {"name": "Boss"}).status_code
        == 409
    )
    assert api(client, "delete", f"/roles/{owner_role['id']}", token).status_code == 409


# ---------------------------------------------------------------------------
# Escalation attacks
# ---------------------------------------------------------------------------
def test_cannot_create_role_with_permissions_you_lack(client, tenant_a) -> None:
    make_staff(
        tenant_a.tenant,
        "manager@alpha.test",
        grants={"rbac.role.create": "all", "rbac.role.view": "all"},
    )
    token = token_for(client, "manager@alpha.test")
    r = api(
        client, "post", "/roles", token, {"name": "God", "grants": [{"code": "staff.user.delete"}]}
    )
    assert r.status_code == 403 and r.json()["code"] == "privilege_escalation"
    ok = api(
        client, "post", "/roles", token, {"name": "Viewer", "grants": [{"code": "rbac.role.view"}]}
    )
    assert ok.status_code == 201


def test_cannot_widen_scope_beyond_your_own(client, tenant_a) -> None:
    make_staff(
        tenant_a.tenant,
        "lead@alpha.test",
        grants={
            "rbac.role.create": "all",
            "staff.user.view": "team",
        },
    )
    token = token_for(client, "lead@alpha.test")
    r = api(
        client,
        "post",
        "/roles",
        token,
        {"name": "Wide", "grants": [{"code": "staff.user.view", "data_scope": "all"}]},
    )
    assert r.status_code == 403
    ok = api(
        client,
        "post",
        "/roles",
        token,
        {"name": "Narrow", "grants": [{"code": "staff.user.view", "data_scope": "own"}]},
    )
    assert ok.status_code == 201


def test_cannot_assign_role_more_powerful_than_yourself(client, tenant_a) -> None:
    make_staff(
        tenant_a.tenant,
        "hr@alpha.test",
        grants={"staff.user.edit": "all", "staff.user.view": "all", "rbac.role.view": "all"},
    )
    target = make_staff(tenant_a.tenant, "new@alpha.test")
    token = token_for(client, "hr@alpha.test")
    with tenant_context(tenant_a.tenant):
        owner_role = Role.objects.get(slug="owner")
    r = api(client, "put", f"/staff/{target.pk}/roles", token, {"role_ids": [str(owner_role.pk)]})
    assert r.status_code == 403 and r.json()["code"] == "privilege_escalation"


def test_cannot_grant_override_you_lack(client, tenant_a) -> None:
    make_staff(
        tenant_a.tenant,
        "hr@alpha.test",
        grants={"staff.user.edit": "all", "staff.user.view": "all"},
    )
    target = make_staff(tenant_a.tenant, "new@alpha.test")
    token = token_for(client, "hr@alpha.test")
    grant = api(
        client,
        "put",
        f"/staff/{target.pk}/overrides",
        token,
        {"overrides": [{"code": "staff.user.delete", "effect": "grant"}]},
    )
    assert grant.status_code == 403
    deny = api(
        client,
        "put",
        f"/staff/{target.pk}/overrides",
        token,
        {"overrides": [{"code": "staff.user.delete", "effect": "deny"}]},
    )
    assert deny.status_code == 200  # restricting is always allowed


def test_cannot_administer_yourself(client, tenant_a) -> None:
    token = owner_token(client)
    me = tenant_a.owner
    for method, path, data in (
        ("put", f"/staff/{me.pk}/roles", {"role_ids": []}),
        ("put", f"/staff/{me.pk}/overrides", {"overrides": []}),
        ("post", f"/staff/{me.pk}/status", {"status": "disabled"}),
        ("delete", f"/staff/{me.pk}", None),
    ):
        r = api(client, method, path, token, data)
        assert r.status_code == 403 and r.json()["code"] == "self_administration", path


def test_last_owner_is_protected(client, tenant_a) -> None:
    make_staff(tenant_a.tenant, "admin2@alpha.test")
    with tenant_context(tenant_a.tenant):
        owner_role = Role.objects.get(slug="owner")
        helper = User.objects.get(email="admin2@alpha.test")
        UserRole.objects.create(user=helper, role=owner_role)
    token = token_for(client, "admin2@alpha.test")
    original = tenant_a.owner
    # Two owners: the helper may disable the original owner...
    assert (
        api(
            client, "post", f"/staff/{original.pk}/status", token, {"status": "disabled"}
        ).status_code
        == 200
    )
    # ...but the original owner, now the helper's only peer, is disabled, so the helper is last.
    second = make_staff(tenant_a.tenant, "admin3@alpha.test")
    with tenant_context(tenant_a.tenant):
        UserRole.objects.create(user=second, role=owner_role)
    third_token = token_for(client, "admin3@alpha.test")
    api(client, "post", f"/staff/{helper.pk}/status", third_token, {"status": "disabled"})
    r = api(
        client,
        "put",
        f"/staff/{second.pk}/roles",
        token_for(client, "admin3@alpha.test"),
        {"role_ids": []},
    )
    assert r.status_code == 403  # self-administration
    # The helper is disabled; admin3 is the last active owner and cannot be disabled by anyone left.
    with tenant_context(tenant_a.tenant):
        assert UserRole.objects.filter(role=owner_role, user__status="active").count() == 1
    with tenant_context(tenant_a.tenant), pytest.raises(governance.RbacError) as exc:
        governance.set_staff_status(original, second, "disabled")
    assert exc.value.code == "last_owner"


# ---------------------------------------------------------------------------
# Overrides & data scopes
# ---------------------------------------------------------------------------
def test_deny_override_beats_role_grant(client, tenant_a) -> None:
    clerk = make_staff(tenant_a.tenant, "clerk@alpha.test", grants={"support.ticket.view": "all"})
    token = owner_token(client)
    r = api(
        client,
        "put",
        f"/staff/{clerk.pk}/overrides",
        token,
        {"overrides": [{"code": "support.ticket.view", "effect": "deny"}]},
    )
    assert r.status_code == 200
    with tenant_context(tenant_a.tenant):
        assert "support.ticket.view" not in effective_permissions(clerk)
    clerk_token = token_for(client, "clerk@alpha.test")
    assert api(client, "get", "/support/tickets", clerk_token).status_code == 403


def test_grant_override_takes_effect_immediately(client, tenant_a) -> None:
    clerk = make_staff(tenant_a.tenant, "clerk@alpha.test")
    clerk_token = token_for(client, "clerk@alpha.test")
    assert api(client, "get", "/audit-logs", clerk_token).status_code == 403
    api(
        client,
        "put",
        f"/staff/{clerk.pk}/overrides",
        owner_token(client),
        {"overrides": [{"code": "audit.log.view", "effect": "grant"}]},
    )
    assert api(client, "get", "/audit-logs", clerk_token).status_code == 200


def test_staff_list_respects_data_scope(client, tenant_a) -> None:
    a = make_staff(tenant_a.tenant, "a@alpha.test", grants={"staff.user.view": "own"})
    b = make_staff(tenant_a.tenant, "b@alpha.test", grants={"staff.user.view": "team"})
    make_staff(tenant_a.tenant, "c@alpha.test")
    token = owner_token(client)
    team = api(
        client, "post", "/teams", token, {"name": "Ops", "member_ids": [str(a.pk), str(b.pk)]}
    )
    assert team.status_code == 201, team.json()

    own = api(client, "get", "/staff", token_for(client, "a@alpha.test")).json()["results"]
    assert [s["email"] for s in own] == ["a@alpha.test"]
    team_view = api(client, "get", "/staff", token_for(client, "b@alpha.test")).json()["results"]
    assert sorted(s["email"] for s in team_view) == ["a@alpha.test", "b@alpha.test"]
    everyone = api(client, "get", "/staff", token).json()["results"]
    assert len(everyone) == 4


def test_scope_queryset_without_permission_is_empty(tenant_a) -> None:
    nobody = make_staff(tenant_a.tenant, "x@alpha.test")
    with tenant_context(tenant_a.tenant):
        qs = scope_queryset(User.objects.all(), nobody, "staff.user.view", owner_field="pk")
        assert qs.count() == 0


# ---------------------------------------------------------------------------
# Staff lifecycle
# ---------------------------------------------------------------------------
def test_invite_accept_and_limited_access(
    client, tenant_a, django_capture_on_commit_callbacks
) -> None:
    token = owner_token(client)
    role = api(
        client,
        "post",
        "/roles",
        token,
        {
            "name": "Support",
            "grants": [{"code": "support.ticket.view"}, {"code": "support.ticket.create"}],
        },
    ).json()
    with django_capture_on_commit_callbacks(execute=True):
        r = api(
            client,
            "post",
            "/staff",
            token,
            {"email": "Agent@Alpha.test", "first_name": "Ana", "role_ids": [role["id"]]},
        )
    assert r.status_code == 201, r.json()
    staff = r.json()
    assert staff["invitation_pending"] is True and staff["roles"][0]["slug"] == "support"
    reset = re.search(r"/admin/reset-password\?token=(\S+)", mail.outbox[-1].body).group(1)
    client.post(
        f"{A}/auth/password/reset",
        {"token": reset, "new_password": "Agent-Pass-2026"},
        format="json",
        HTTP_HOST=host("alpha"),
    )
    agent = login(
        client,
        prefix=A,
        host_name=host("alpha"),
        email="agent@alpha.test",
        password="Agent-Pass-2026",
    ).json()["access_token"]

    assert api(client, "get", "/support/tickets", agent).status_code == 200
    assert api(client, "get", "/staff", agent).status_code == 403
    assert api(client, "get", "/audit-logs", agent).status_code == 403
    me = client.get(f"{A}/auth/me", HTTP_HOST=host("alpha"), **bearer(agent)).json()
    assert set(me["permissions"]) == {"support.ticket.view", "support.ticket.create"}

    dup = api(client, "post", "/staff", token, {"email": "agent@alpha.test"})
    assert dup.status_code == 409


def test_plan_staff_limit(client, tenant_a, make_plan) -> None:
    from apps.subscriptions.services import assign_plan

    assign_plan(tenant_a.tenant, make_plan("solo", max_staff=2))
    token = owner_token(client)
    assert api(client, "post", "/staff", token, {"email": "one@alpha.test"}).status_code == 201
    r = api(client, "post", "/staff", token, {"email": "two@alpha.test"})
    assert r.status_code == 409 and r.json()["code"] == "plan_limit"


def test_disabling_staff_revokes_sessions(client, tenant_a) -> None:
    clerk = make_staff(tenant_a.tenant, "clerk@alpha.test")
    clerk_token = token_for(client, "clerk@alpha.test")
    r = api(
        client, "post", f"/staff/{clerk.pk}/status", owner_token(client), {"status": "disabled"}
    )
    assert r.status_code == 200 and r.json()["status"] == "disabled"
    assert (
        client.get(f"{A}/auth/me", HTTP_HOST=host("alpha"), **bearer(clerk_token)).status_code
        == 401
    )


def test_remove_staff_and_history_protection(client, tenant_a) -> None:
    token = owner_token(client)
    temp = make_staff(tenant_a.tenant, "temp@alpha.test")
    assert api(client, "delete", f"/staff/{temp.pk}", token).status_code == 204
    writer = make_staff(
        tenant_a.tenant,
        "writer@alpha.test",
        grants={"support.ticket.create": "all", "support.ticket.view": "all"},
    )
    api(
        client,
        "post",
        "/support/tickets",
        token_for(client, "writer@alpha.test"),
        {"subject": "s", "body": "b"},
    )
    r = api(client, "delete", f"/staff/{writer.pk}", token)
    assert r.status_code == 409 and r.json()["code"] == "has_history"


def test_staff_endpoints_are_tenant_isolated(client, tenant_a, tenant_b) -> None:
    bravo_clerk = make_staff(tenant_b.tenant, "clerk@bravo.test")
    token = owner_token(client, "alpha")
    assert api(client, "get", f"/staff/{bravo_clerk.pk}", token).status_code == 404
    assert (
        api(
            client, "post", f"/staff/{bravo_clerk.pk}/status", token, {"status": "disabled"}
        ).status_code
        == 404
    )
    with tenant_context(tenant_b.tenant):
        bravo_owner_role = Role.objects.get(slug="owner")
    target = make_staff(tenant_a.tenant, "t@alpha.test")
    r = api(
        client, "put", f"/staff/{target.pk}/roles", token, {"role_ids": [str(bravo_owner_role.pk)]}
    )
    assert r.status_code == 404


def test_customers_are_not_staff(client, tenant_a, make_customer) -> None:
    customer = make_customer(tenant_a)
    token = owner_token(client)
    assert all(
        s["email"] != customer.email for s in api(client, "get", "/staff", token).json()["results"]
    )
    assert api(client, "get", f"/staff/{customer.pk}", token).status_code == 404


# ---------------------------------------------------------------------------
# Platform staff
# ---------------------------------------------------------------------------
def test_platform_staff_management(
    client, platform_admin, django_capture_on_commit_callbacks
) -> None:
    token = login(client, prefix=P, host_name=CONSOLE, email="root@platform.test").json()[
        "access_token"
    ]

    def p(method, path, data=None):
        kwargs = {"format": "json"} if method != "get" else {}
        return getattr(client, method)(
            f"{P}{path}",
            data if data is not None else {},
            HTTP_HOST=CONSOLE,
            **kwargs,
            **bearer(token),
        )

    perms = {x["code"] for x in p("get", "/permissions").json()}
    assert perms and all(c.startswith("platform.") for c in perms)
    role = p(
        "post",
        "/roles",
        {
            "name": "Support desk",
            "grants": [{"code": "platform.support.view"}, {"code": "platform.support.edit"}],
        },
    )
    assert role.status_code == 201, role.json()
    with django_capture_on_commit_callbacks(execute=True):
        inv = p("post", "/staff", {"email": "desk@platform.test", "role_ids": [role.json()["id"]]})
    assert inv.status_code == 201, inv.json()
    assert "http://console.localhost/admin/reset-password?token=" in mail.outbox[-1].body
    token_str = re.search(r"token=(\S+)", mail.outbox[-1].body).group(1)
    assert (
        client.post(
            f"{P}/auth/password/reset",
            {"token": token_str, "new_password": "Desk-Pass-2026"},
            format="json",
            HTTP_HOST=CONSOLE,
        ).status_code
        == 204
    )
    desk = login(
        client, prefix=P, host_name=CONSOLE, email="desk@platform.test", password="Desk-Pass-2026"
    ).json()["access_token"]
    assert client.get(f"{P}/support/tickets", HTTP_HOST=CONSOLE, **bearer(desk)).status_code == 200
    assert client.get(f"{P}/tenants", HTTP_HOST=CONSOLE, **bearer(desk)).status_code == 403

    # A tenant role id is not usable on the platform side.
    with platform_context():
        assert not Role.objects.filter(tenant__isnull=False).exists()


def test_platform_forgot_password(
    client, platform_admin, django_capture_on_commit_callbacks
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(
            f"{P}/auth/password/forgot",
            {"email": "root@platform.test"},
            format="json",
            HTTP_HOST=CONSOLE,
        )
    assert r.status_code == 202
    assert "console.localhost/admin/reset-password" in mail.outbox[-1].body


def test_db_blocks_cross_tenant_override(tenant_a, tenant_b) -> None:
    from django.db import IntegrityError, transaction

    from apps.rbac.models import UserPermissionOverride

    with rls_bypass(), pytest.raises(IntegrityError), transaction.atomic():
        UserPermissionOverride.objects.bulk_create(
            [
                UserPermissionOverride(
                    user=tenant_a.owner,
                    permission=Permission.objects.get(code="staff.user.view"),
                    effect="grant",
                    tenant_id=tenant_b.tenant.pk,
                )
            ]
        )
