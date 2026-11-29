"""RBAC services: catalog sync, system role bootstrap, role assignment."""

from __future__ import annotations

from django.db import transaction

from apps.accounts.models import PrincipalType, User
from apps.rbac import registry
from apps.rbac.models import (
    DataScope,
    Permission,
    PermissionLevel,
    Role,
    RolePermission,
    UserRole,
)
from apps.rbac.selectors import bump_rbac_version
from apps.tenancy.models import Tenant
from core.tenant_context import rls_bypass, tenant_context

OWNER_SLUG = "owner"
PLATFORM_OWNER_SLUG = "platform-owner"


class RoleAssignmentError(ValueError):
    pass


def sync_permissions() -> dict[str, int]:
    """Upsert the code registry into rbac_permission and top up system roles."""
    defs = registry.all_permissions()
    created = updated = deactivated = 0
    with rls_bypass():
        existing = {p.code: p for p in Permission.objects.all()}
        for code, d in defs.items():
            perm = existing.get(code)
            fields = {
                "level": d.level,
                "module_code": d.module_code,
                "resource": d.resource,
                "action": d.action,
                "description": d.description,
                "is_active": True,
            }
            if perm is None:
                Permission.objects.create(code=code, **fields)
                created += 1
            elif any(getattr(perm, k) != v for k, v in fields.items()):
                for k, v in fields.items():
                    setattr(perm, k, v)
                perm.save()
                updated += 1
        stale = Permission.objects.filter(is_active=True).exclude(code__in=defs.keys())
        deactivated = stale.update(is_active=False)

        # System roles always hold every active permission of their level.
        for role in Role.objects.filter(is_system=True):
            _grant_all(role)
    bump_rbac_version(None)
    return {"created": created, "updated": updated, "deactivated": deactivated}


def _grant_all(role: Role) -> None:
    level = PermissionLevel.PLATFORM if role.tenant_id is None else PermissionLevel.TENANT
    have = set(RolePermission.objects.filter(role=role).values_list("permission_id", flat=True))
    missing = Permission.objects.filter(level=level, is_active=True).exclude(pk__in=have)
    RolePermission.objects.bulk_create(
        [
            RolePermission(
                role=role, permission=p, tenant_id=role.tenant_id, data_scope=DataScope.ALL
            )
            for p in missing
        ]
    )


@transaction.atomic
def bootstrap_tenant_owner_role(tenant: Tenant) -> Role:
    with tenant_context(tenant):
        role, _ = Role.objects.get_or_create(
            slug=OWNER_SLUG,
            defaults={
                "name": "Owner",
                "description": "Full access to this store. System role; cannot be removed.",
                "is_system": True,
            },
        )
        _grant_all(role)
        bump_rbac_version(tenant.pk)
        return role


def bootstrap_platform_owner_role() -> Role:
    """Must be called in platform context (or bypass)."""
    role = Role.unscoped.filter(tenant__isnull=True, slug=PLATFORM_OWNER_SLUG).first()
    if role is None:
        role = Role(
            slug=PLATFORM_OWNER_SLUG,
            name="Platform Owner",
            description="Full platform access. System role; cannot be removed.",
            is_system=True,
        )
        role.save()
    _grant_all(role)
    bump_rbac_version(None)
    return role


def assign_role(user: User, role: Role) -> UserRole:
    if user.tenant_id != role.tenant_id:
        raise RoleAssignmentError("User and role belong to different tenants.")
    if role.tenant_id is None and user.principal_type != PrincipalType.PLATFORM_STAFF:
        raise RoleAssignmentError("Platform roles can only be assigned to platform staff.")
    if role.tenant_id is not None and user.principal_type not in (
        PrincipalType.TENANT_STAFF,
        PrincipalType.SELLER,
    ):
        raise RoleAssignmentError("Tenant roles can only be assigned to staff or sellers.")
    link, _ = UserRole.objects.get_or_create(user=user, role=role, tenant_id=role.tenant_id)
    bump_rbac_version(role.tenant_id)
    return link
