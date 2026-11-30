"""RBAC administration with escalation and lock-out protection.

Rules (docs/phase-3-plan.md):
1. No privilege escalation: an actor can only grant permissions they hold, with a data scope
   no wider than their own (role edits, role assignment, grant overrides, invitations).
2. System roles (Owner / Platform Owner) cannot be edited or deleted, and the last active
   holder of a system role cannot lose it, be disabled or be removed.
3. No self-administration: actors cannot change their own roles, overrides or status.
4. Changes take effect immediately (RBAC version bump; disabling revokes sessions).
5. Platform and tenant permissions never mix (level checks here + DB triggers).
Every change is audited.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.utils.text import slugify

from apps.accounts.models import AuthSession, PrincipalType, User, UserManager
from apps.accounts.sessions import revoke_all_for_user
from apps.audit import services as audit
from apps.rbac.models import (
    SCOPE_RANK,
    DataScope,
    Permission,
    PermissionLevel,
    Role,
    RolePermission,
    UserPermissionOverride,
    UserRole,
)
from apps.rbac.selectors import bump_rbac_version, effective_permissions


class RbacError(Exception):
    def __init__(self, code: str, detail: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail
        self.status = status


@dataclass(frozen=True, slots=True)
class OverrideSpec:
    code: str
    effect: str
    data_scope: str = DataScope.ALL


def _level_for(user: User) -> str:
    return PermissionLevel.PLATFORM if user.tenant_id is None else PermissionLevel.TENANT


def _bump(actor: User) -> None:
    bump_rbac_version(actor.tenant_id)


# ---------------------------------------------------------------------------
# Escalation checks
# ---------------------------------------------------------------------------
def ensure_can_grant(actor: User, grants: dict[str, str]) -> None:
    held = effective_permissions(actor)
    missing = [
        code
        for code, scope in grants.items()
        if code not in held or SCOPE_RANK[scope] > SCOPE_RANK[held[code]]
    ]
    if missing:
        raise RbacError(
            "privilege_escalation",
            "You cannot grant permissions (or wider scopes) that you do not hold: "
            + ", ".join(sorted(missing)),
            403,
        )


def role_grants(role: Role) -> dict[str, str]:
    return dict(
        RolePermission.objects.filter(role=role, permission__is_active=True).values_list(
            "permission__code", "data_scope"
        )
    )


def _resolve_permissions(actor: User, grants: dict[str, str]) -> dict[str, Permission]:
    for scope in grants.values():
        if scope not in SCOPE_RANK:
            raise RbacError("invalid_scope", f"Unknown data scope '{scope}'.")
    perms = {
        p.code: p
        for p in Permission.objects.filter(
            code__in=grants.keys(), is_active=True, level=_level_for(actor)
        )
    }
    unknown = sorted(set(grants) - set(perms))
    if unknown:
        raise RbacError("unknown_permission", "Unknown permissions: " + ", ".join(unknown))
    return perms


def _not_self(actor: User, target: User) -> None:
    if actor.pk == target.pk:
        raise RbacError(
            "self_administration",
            "You cannot change your own access. Ask another administrator.",
            403,
        )


def _same_realm(actor: User, target: User) -> None:
    if actor.tenant_id != target.tenant_id or target.principal_type not in (
        PrincipalType.PLATFORM_STAFF,
        PrincipalType.TENANT_STAFF,
        PrincipalType.SELLER,
    ):
        raise RbacError("not_found", "Staff member not found.", 404)


def _protect_last_system_holder(user: User, *, losing_roles: Iterable[Role]) -> None:
    for role in losing_roles:
        if not role.is_system:
            continue
        others = (
            UserRole.objects.filter(role=role, user__status=User.Status.ACTIVE)
            .exclude(user=user)
            .exists()
        )
        if not others:
            raise RbacError(
                "last_owner",
                f"{user.email} is the last active holder of the {role.name} role.",
                409,
            )


# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------
def _unique_slug(name: str, exclude_pk: object = None) -> str:
    base = slugify(name)[:90] or "role"
    slug, n = base, 2
    while Role.objects.filter(slug=slug).exclude(pk=exclude_pk).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug


def _write_grants(role: Role, perms: dict[str, Permission], grants: dict[str, str]) -> None:
    RolePermission.objects.filter(role=role).delete()
    RolePermission.objects.bulk_create(
        [
            RolePermission(role=role, permission=perms[c], data_scope=s, tenant_id=role.tenant_id)
            for c, s in grants.items()
        ]
    )


@transaction.atomic
def create_role(actor: User, *, name: str, description: str, grants: dict[str, str]) -> Role:
    perms = _resolve_permissions(actor, grants)
    ensure_can_grant(actor, grants)
    role = Role(name=name.strip(), description=description, slug=_unique_slug(name))
    role.save()
    _write_grants(role, perms, grants)
    _bump(actor)
    audit.record(
        "rbac.role_created", actor=actor, target=role, changes={"name": role.name, "grants": grants}
    )
    return role


@transaction.atomic
def update_role(
    actor: User,
    role: Role,
    *,
    name: str | None = None,
    description: str | None = None,
    grants: dict[str, str] | None = None,
) -> Role:
    if role.is_system:
        raise RbacError("system_role", "System roles cannot be changed.", 409)
    changes: dict[str, object] = {}
    if name is not None and name.strip() != role.name:
        role.name = name.strip()
        changes["name"] = role.name
    if description is not None:
        role.description = description
    role.save()
    if grants is not None:
        perms = _resolve_permissions(actor, grants)
        current = role_grants(role)
        # Only additions or widenings must be held by the actor; removals are always allowed.
        added = {
            c: s
            for c, s in grants.items()
            if c not in current or SCOPE_RANK[s] > SCOPE_RANK[current[c]]
        }
        ensure_can_grant(actor, added)
        _write_grants(role, perms, grants)
        changes["grants"] = grants
    _bump(actor)
    audit.record("rbac.role_updated", actor=actor, target=role, changes=changes)
    return role


@transaction.atomic
def delete_role(actor: User, role: Role) -> None:
    if role.is_system:
        raise RbacError("system_role", "System roles cannot be deleted.", 409)
    audit.record(
        "rbac.role_deleted",
        actor=actor,
        target=role,
        changes={"name": role.name, "holders": role.user_links.count()},
    )
    role.delete()
    _bump(actor)


# ---------------------------------------------------------------------------
# Assignments and overrides
# ---------------------------------------------------------------------------
@transaction.atomic
def set_user_roles(actor: User, user: User, roles: list[Role]) -> list[Role]:
    _same_realm(actor, user)
    _not_self(actor, user)
    current = {
        link.role_id: link.role
        for link in UserRole.objects.select_related("role").filter(user=user)
    }
    wanted = {r.pk: r for r in roles}
    for role in wanted.values():
        if role.tenant_id != user.tenant_id:
            raise RbacError("not_found", "Role not found.", 404)
    added = [r for pk, r in wanted.items() if pk not in current]
    removed = [r for pk, r in current.items() if pk not in wanted]
    for role in added:
        ensure_can_grant(actor, role_grants(role))
    _protect_last_system_holder(user, losing_roles=removed)
    UserRole.objects.filter(user=user, role_id__in=[r.pk for r in removed]).delete()
    UserRole.objects.bulk_create(
        [UserRole(user=user, role=r, tenant_id=user.tenant_id) for r in added]
    )
    _bump(actor)
    audit.record(
        "rbac.user_roles_changed",
        actor=actor,
        target=user,
        changes={"added": [r.slug for r in added], "removed": [r.slug for r in removed]},
    )
    return list(wanted.values())


@transaction.atomic
def set_user_overrides(actor: User, user: User, specs: list[OverrideSpec]) -> None:
    _same_realm(actor, user)
    _not_self(actor, user)
    grants = {
        s.code: s.data_scope for s in specs if s.effect == UserPermissionOverride.Effect.GRANT
    }
    all_codes = {s.code: DataScope.ALL for s in specs}
    perms = _resolve_permissions(actor, all_codes)
    for s in specs:
        if s.effect not in UserPermissionOverride.Effect.values:
            raise RbacError("invalid_effect", f"Unknown effect '{s.effect}'.")
    ensure_can_grant(actor, grants)
    UserPermissionOverride.objects.filter(user=user).delete()
    UserPermissionOverride.objects.bulk_create(
        [
            UserPermissionOverride(
                user=user,
                permission=perms[s.code],
                effect=s.effect,
                data_scope=s.data_scope,
                tenant_id=user.tenant_id,
            )
            for s in specs
        ]
    )
    _bump(actor)
    audit.record(
        "rbac.user_overrides_changed",
        actor=actor,
        target=user,
        changes={
            "overrides": [
                {"code": s.code, "effect": s.effect, "scope": s.data_scope} for s in specs
            ]
        },
    )


# ---------------------------------------------------------------------------
# Staff lifecycle
# ---------------------------------------------------------------------------
def _staff_limit_check(actor: User) -> None:
    if actor.tenant_id is None:
        return
    from apps.subscriptions.services import current_subscription
    from apps.tenancy.models import Tenant

    sub = current_subscription(Tenant.objects.get(pk=actor.tenant_id))
    if sub is None or sub.plan.max_staff is None:
        return
    count = (
        User.objects.filter(principal_type=PrincipalType.TENANT_STAFF)
        .exclude(status=User.Status.DISABLED)
        .count()
    )
    if count >= sub.plan.max_staff:
        raise RbacError(
            "plan_limit",
            f"Your plan allows {sub.plan.max_staff} staff members. Upgrade to invite more.",
            409,
        )


@transaction.atomic
def invite_staff(
    actor: User,
    *,
    email: str,
    first_name: str = "",
    last_name: str = "",
    roles: list[Role] | None = None,
) -> User:
    _staff_limit_check(actor)
    roles = roles or []
    for role in roles:
        if role.tenant_id != actor.tenant_id:
            raise RbacError("not_found", "Role not found.", 404)
        ensure_can_grant(actor, role_grants(role))
    principal = (
        PrincipalType.PLATFORM_STAFF if actor.tenant_id is None else PrincipalType.TENANT_STAFF
    )
    user = User(
        principal_type=principal,
        email=UserManager.normalize_email(email),
        first_name=first_name,
        last_name=last_name,
    )
    user.set_unusable_password()
    try:
        with transaction.atomic():
            user.save()
    except IntegrityError as exc:
        raise RbacError(
            "email_taken", "A staff member with this email already exists.", 409
        ) from exc
    UserRole.objects.bulk_create(
        [UserRole(user=user, role=r, tenant_id=user.tenant_id) for r in roles]
    )
    _bump(actor)
    audit.record(
        "rbac.staff_invited",
        actor=actor,
        target=user,
        changes={"email": user.email, "roles": [r.slug for r in roles]},
    )
    send_invitation(user)
    return user


def send_invitation(user: User) -> None:
    from apps.accounts.models import OneTimeToken
    from apps.notifications.tasks import send_account_email, send_platform_account_email

    user_id = str(user.pk)
    if user.tenant_id is None:
        transaction.on_commit(
            lambda: send_platform_account_email.delay(
                user_id=user_id, purpose=OneTimeToken.Purpose.PASSWORD_RESET, variant="invite"
            )
        )
    else:
        tenant_id = str(user.tenant_id)
        transaction.on_commit(
            lambda: send_account_email.delay(
                tenant_id=tenant_id,
                user_id=user_id,
                purpose=OneTimeToken.Purpose.PASSWORD_RESET,
                variant="invite",
            )
        )


@transaction.atomic
def set_staff_status(actor: User, user: User, status: str) -> User:
    _same_realm(actor, user)
    _not_self(actor, user)
    if status not in User.Status.values:
        raise RbacError("invalid_status", "Unknown status.")
    if status == User.Status.DISABLED:
        _protect_last_system_holder(
            user,
            losing_roles=[
                link.role for link in UserRole.objects.select_related("role").filter(user=user)
            ],
        )
    previous = user.status
    user.status = status
    user.save(update_fields=["status", "updated_at"])
    if status == User.Status.DISABLED:
        revoke_all_for_user(user, AuthSession.RevokeReason.ADMIN)
    audit.record(
        "rbac.staff_status_changed",
        actor=actor,
        target=user,
        changes={"from": previous, "to": status},
    )
    return user


@transaction.atomic
def remove_staff(actor: User, user: User) -> None:
    _same_realm(actor, user)
    _not_self(actor, user)
    _protect_last_system_holder(
        user,
        losing_roles=[
            link.role for link in UserRole.objects.select_related("role").filter(user=user)
        ],
    )
    email = user.email
    try:
        with transaction.atomic():
            user.delete()
    except ProtectedError as exc:
        raise RbacError(
            "has_history",
            "This person has records (e.g. support tickets) that must be kept. "
            "Disable them instead.",
            409,
        ) from exc
    _bump(actor)
    audit.record(
        "rbac.staff_removed", actor=actor, target_type="accounts.user", changes={"email": email}
    )
