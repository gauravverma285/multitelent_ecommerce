"""Dynamic RBAC storage.

* ``Permission`` - global catalog synced from code (``rbac_permissions.py``).
* ``Role``       - tenant roles (tenant set) or platform roles (tenant NULL).
* ``RolePermission`` / ``UserRole`` - carry a denormalised ``tenant`` so RLS
  applies; DB triggers (migration 0002) guarantee the tenant and level of every
  link match, so platform and tenant permissions can never be mixed.
"""

from __future__ import annotations

from django.db import models

from core.models import TenantOptionalModel, TimeStampedModel, UUIDModel


class PermissionLevel(models.TextChoices):
    PLATFORM = "platform", "Platform"
    TENANT = "tenant", "Tenant"


class DataScope(models.TextChoices):
    OWN = "own", "Own records"
    ASSIGNED = "assigned", "Assigned records"
    TEAM = "team", "Team records"
    ALL = "all", "All records"


# Widest wins when several roles grant the same permission.
SCOPE_RANK = {DataScope.OWN: 1, DataScope.ASSIGNED: 2, DataScope.TEAM: 3, DataScope.ALL: 4}


class Permission(UUIDModel, TimeStampedModel):
    code = models.CharField(max_length=150, unique=True)
    level = models.CharField(max_length=10, choices=PermissionLevel.choices)
    module_code = models.CharField(max_length=64)
    resource = models.CharField(max_length=64)
    action = models.CharField(max_length=32)
    description = models.CharField(max_length=255, blank=True)
    # Permissions removed from code are deactivated, never deleted (audit trail).
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "rbac_permission"
        indexes = [models.Index(fields=["level", "module_code"])]

    def __str__(self) -> str:
        return self.code


class Role(TenantOptionalModel):
    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    # System roles (tenant Owner, platform Owner) cannot be deleted or emptied.
    is_system = models.BooleanField(default=False)
    permissions = models.ManyToManyField(Permission, through="RolePermission", related_name="roles")

    class Meta:
        db_table = "rbac_role"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_role_slug_per_tenant", nulls_distinct=False
            )
        ]

    def __str__(self) -> str:
        return self.name


class RolePermission(TenantOptionalModel):
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="grants")
    permission = models.ForeignKey(Permission, on_delete=models.CASCADE, related_name="+")
    data_scope = models.CharField(max_length=10, choices=DataScope.choices, default=DataScope.ALL)

    class Meta:
        db_table = "rbac_role_permission"
        constraints = [
            models.UniqueConstraint(fields=["role", "permission"], name="uniq_role_permission")
        ]


class UserRole(TenantOptionalModel):
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="role_links")
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="user_links")

    class Meta:
        db_table = "rbac_user_role"
        constraints = [models.UniqueConstraint(fields=["user", "role"], name="uniq_user_role")]
        indexes = [models.Index(fields=["tenant", "user"])]


class UserPermissionOverride(TenantOptionalModel):
    """Per-user exception to role grants. DENY always wins over any role grant."""

    class Effect(models.TextChoices):
        GRANT = "grant", "Grant"
        DENY = "deny", "Deny"

    user = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="permission_overrides"
    )
    permission = models.ForeignKey(Permission, on_delete=models.CASCADE, related_name="+")
    effect = models.CharField(max_length=5, choices=Effect.choices)
    # Scope of a GRANT; ignored for DENY.
    data_scope = models.CharField(max_length=10, choices=DataScope.choices, default=DataScope.ALL)

    class Meta:
        db_table = "rbac_user_permission_override"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "permission"], name="uniq_user_permission_override"
            )
        ]


class Team(TenantOptionalModel):
    """Group of staff; basis of the ``team`` data scope."""

    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    members = models.ManyToManyField(
        "accounts.User", through="TeamMembership", related_name="teams"
    )

    class Meta:
        db_table = "rbac_team"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_team_slug_per_tenant", nulls_distinct=False
            )
        ]

    def __str__(self) -> str:
        return self.name


class TeamMembership(TenantOptionalModel):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="team_memberships"
    )

    class Meta:
        db_table = "rbac_team_membership"
        constraints = [models.UniqueConstraint(fields=["team", "user"], name="uniq_team_member")]
