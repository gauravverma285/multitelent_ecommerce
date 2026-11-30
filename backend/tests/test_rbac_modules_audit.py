"""RBAC foundation, feature modules and audit log."""

from __future__ import annotations

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError, IntegrityError, transaction
from django.test import RequestFactory
from rest_framework.request import Request

from apps.accounts.models import PrincipalType, User
from apps.audit import services as audit
from apps.audit.models import AuditLog
from apps.modules.permissions import RequiresModule
from apps.modules.services import enabled_module_codes, set_module_enabled
from apps.rbac import registry
from apps.rbac.models import Permission, Role, RolePermission, UserRole
from apps.rbac.permissions import HasPermission
from apps.rbac.selectors import effective_permissions
from apps.rbac.services import (
    RoleAssignmentError,
    assign_role,
    bootstrap_platform_owner_role,
    sync_permissions,
)
from core.tenant_context import platform_context, rls_bypass, tenant_context

pytestmark = pytest.mark.django_db


def _drf_request(user, tenant=None) -> Request:
    django_request = RequestFactory().get("/")
    django_request.tenant = tenant
    request = Request(django_request)
    request.user = user
    return request


def _staff(created, email: str = "clerk@alpha.test") -> User:
    with tenant_context(created.tenant):
        user = User(principal_type=PrincipalType.TENANT_STAFF, email=email)
        user.set_password("x")
        user.save()
    return user


# ---------------------------------------------------------------------------
# Permission catalog & system roles
# ---------------------------------------------------------------------------
def test_catalog_synced_from_registry() -> None:
    with rls_bypass():
        codes = set(Permission.objects.filter(is_active=True).values_list("code", flat=True))
    assert codes == set(registry.all_permissions())


def test_removed_permissions_are_deactivated_not_deleted(tenant_a) -> None:
    with rls_bypass():
        Permission.objects.create(
            code="legacy.thing.view",
            level="tenant",
            module_code="legacy",
            resource="thing",
            action="view",
        )
    sync_permissions()
    with rls_bypass():
        assert Permission.objects.get(code="legacy.thing.view").is_active is False


def test_owner_role_holds_all_tenant_permissions(tenant_a) -> None:
    tenant_codes = {c for c, d in registry.all_permissions().items() if d.level == "tenant"}
    with tenant_context(tenant_a.tenant):
        assert set(effective_permissions(tenant_a.owner)) == tenant_codes


def test_platform_owner_holds_only_platform_permissions(platform_admin) -> None:
    with platform_context():
        perms = effective_permissions(platform_admin)
    assert perms and all(code.startswith("platform.") for code in perms)


def test_new_staff_member_has_no_permissions(tenant_a) -> None:
    clerk = _staff(tenant_a)
    with tenant_context(tenant_a.tenant):
        assert effective_permissions(clerk) == {}


def test_custom_role_grants_and_cache_invalidation(tenant_a) -> None:
    clerk = _staff(tenant_a)
    with tenant_context(tenant_a.tenant):
        assert effective_permissions(clerk) == {}  # cached empty set
        role = Role.objects.create(name="Support", slug="support")
        perm = Permission.objects.get(code="staff.user.view")
        RolePermission.objects.create(role=role, permission=perm, data_scope="team")
        assign_role(clerk, role)  # bumps rbac version
        assert effective_permissions(clerk) == {"staff.user.view": "team"}


def test_widest_data_scope_wins(tenant_a) -> None:
    clerk = _staff(tenant_a)
    with tenant_context(tenant_a.tenant):
        perm = Permission.objects.get(code="staff.user.view")
        for slug, scope in (("r-own", "own"), ("r-all", "all")):
            role = Role.objects.create(name=slug, slug=slug)
            RolePermission.objects.create(role=role, permission=perm, data_scope=scope)
            assign_role(clerk, role)
        assert effective_permissions(clerk)["staff.user.view"] == "all"


# ---------------------------------------------------------------------------
# Platform / tenant separation (service + database triggers)
# ---------------------------------------------------------------------------
def test_service_refuses_platform_role_for_tenant_user(tenant_a, platform_admin) -> None:
    with platform_context():
        platform_role = bootstrap_platform_owner_role()
    with pytest.raises(RoleAssignmentError):
        assign_role(tenant_a.owner, platform_role)


def test_service_refuses_tenant_role_for_customer(tenant_a, make_customer) -> None:
    customer = make_customer(tenant_a)
    with tenant_context(tenant_a.tenant):
        role = Role.objects.get(slug="owner")
        with pytest.raises(RoleAssignmentError):
            assign_role(customer, role)


def test_db_trigger_blocks_platform_permission_on_tenant_role(tenant_a) -> None:
    with tenant_context(tenant_a.tenant):
        role = Role.objects.create(name="Sneaky", slug="sneaky")
        platform_perm = Permission.objects.get(code="platform.role.view")
        with pytest.raises(IntegrityError), transaction.atomic():
            RolePermission.objects.bulk_create(
                [RolePermission(role=role, permission=platform_perm, tenant_id=role.tenant_id)]
            )


def test_db_trigger_blocks_cross_tenant_assignment(tenant_a, tenant_b) -> None:
    with rls_bypass():
        role_b = Role.objects.get(tenant=tenant_b.tenant, slug="owner")
        with pytest.raises(IntegrityError), transaction.atomic():
            UserRole.objects.bulk_create(
                [UserRole(user=tenant_a.owner, role=role_b, tenant_id=tenant_a.tenant.pk)]
            )


def test_has_permission_rejects_unknown_codes() -> None:
    with pytest.raises(ImproperlyConfigured):
        HasPermission("staff.user.fly")


def test_has_permission_checks(tenant_a) -> None:
    check = HasPermission("staff.user.edit")()
    clerk = _staff(tenant_a)
    with tenant_context(tenant_a.tenant):
        assert check.has_permission(_drf_request(tenant_a.owner, tenant_a.tenant), None)
        assert not check.has_permission(_drf_request(clerk, tenant_a.tenant), None)
        assert not check.has_permission(_drf_request(AnonymousUser(), tenant_a.tenant), None)


# ---------------------------------------------------------------------------
# Modules / feature flags
# ---------------------------------------------------------------------------
def test_multivendor_is_never_enabled_automatically(tenant_a) -> None:
    with tenant_context(tenant_a.tenant):
        assert enabled_module_codes() == frozenset(
            {"builder", "catalog", "core", "inventory", "orders"}
        )


def test_requires_module_gate(tenant_a, tenant_b, make_plan) -> None:
    from apps.modules.services import ModuleNotEntitled
    from apps.subscriptions.services import assign_plan

    gate = RequiresModule("multivendor")()
    with tenant_context(tenant_b.tenant), pytest.raises(ModuleNotEntitled):
        set_module_enabled("multivendor", True)  # no plan includes it
    assign_plan(tenant_a.tenant, make_plan("market", modules=("multivendor",)))
    with tenant_context(tenant_a.tenant):
        assert not gate.has_permission(_drf_request(tenant_a.owner, tenant_a.tenant), None)
        set_module_enabled("multivendor", True)
        assert gate.has_permission(_drf_request(tenant_a.owner, tenant_a.tenant), None)
    with tenant_context(tenant_b.tenant):
        assert not gate.has_permission(_drf_request(tenant_b.owner, tenant_b.tenant), None)


def test_core_module_cannot_be_disabled(tenant_a) -> None:
    with tenant_context(tenant_a.tenant), pytest.raises(ValueError):
        set_module_enabled("core", False)


def test_unknown_module_gate_rejected() -> None:
    with pytest.raises(ImproperlyConfigured):
        RequiresModule("teleport")


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------
def test_audit_log_is_append_only(tenant_a) -> None:
    with tenant_context(tenant_a.tenant):
        entry = audit.record("test.event", target=tenant_a.owner)
        with pytest.raises(DatabaseError), transaction.atomic():
            AuditLog.objects.filter(pk=entry.pk).update(action="tampered")
        with pytest.raises(DatabaseError), transaction.atomic():
            AuditLog.objects.filter(pk=entry.pk).delete()


def test_audit_entries_are_tenant_scoped(tenant_a, tenant_b) -> None:
    with tenant_context(tenant_a.tenant):
        audit.record("test.alpha")
    with tenant_context(tenant_b.tenant):
        assert not AuditLog.objects.filter(action="test.alpha").exists()
