"""Permission resolution (read side).

Effective permissions are cached per ``(tenant, user, token_version,
rbac_version)``. Any role/grant change bumps the tenant's ``rbac_version``,
so stale permission sets are never served.
"""

from __future__ import annotations

import uuid
from typing import Any

from django.core.cache import cache
from django.db.models import Q, QuerySet

from apps.accounts.models import User
from apps.rbac.models import (
    SCOPE_RANK,
    DataScope,
    PermissionLevel,
    RolePermission,
    TeamMembership,
    UserPermissionOverride,
)
from core.cache import platform_key, tenant_key

_TTL = 600


def _version_key(tenant_id: uuid.UUID | None) -> str:
    if tenant_id is None:
        return platform_key("rbac", "version")
    return tenant_key("rbac", "version", tenant_id=tenant_id)


def rbac_version(tenant_id: uuid.UUID | None) -> int:
    key = _version_key(tenant_id)
    value = cache.get(key)
    if value is None:
        cache.add(key, 1, None)
        value = cache.get(key, 1)
    return int(value)


def bump_rbac_version(tenant_id: uuid.UUID | None) -> None:
    key = _version_key(tenant_id)
    if not cache.add(key, 2, None):
        try:
            cache.incr(key)
        except ValueError:
            cache.set(key, 2, None)


def effective_permissions(user: User) -> dict[str, str]:
    """Return ``{permission_code: widest_data_scope}`` for ``user``."""
    if not user or not user.is_authenticated:
        return {}
    version = rbac_version(user.tenant_id)
    suffix = f"{user.pk}:{user.token_version}:{version}"
    key = (
        platform_key("rbac.perms", suffix)
        if user.tenant_id is None
        else tenant_key("rbac.perms", suffix, tenant_id=user.tenant_id)
    )
    cached = cache.get(key)
    if cached is not None:
        return dict(cached)

    expected_level = PermissionLevel.PLATFORM if user.tenant_id is None else PermissionLevel.TENANT
    rows = (
        RolePermission.objects.filter(
            role__user_links__user=user,
            permission__is_active=True,
            permission__level=expected_level,
        )
        .values_list("permission__code", "data_scope")
        .distinct()
    )
    result: dict[str, str] = {}
    for code, scope in rows:
        if code not in result or SCOPE_RANK[scope] > SCOPE_RANK[result[code]]:
            result[code] = scope

    # Per-user overrides: grants add or widen; denies always win.
    overrides = UserPermissionOverride.objects.filter(
        user=user, permission__is_active=True, permission__level=expected_level
    ).values_list("permission__code", "effect", "data_scope")
    denied: set[str] = set()
    for code, effect, scope in overrides:
        if effect == UserPermissionOverride.Effect.DENY:
            denied.add(code)
        elif code not in result or SCOPE_RANK[scope] > SCOPE_RANK[result[code]]:
            result[code] = scope
    for code in denied:
        result.pop(code, None)

    cache.set(key, result, _TTL)
    return result


def has_permission(user: User, code: str) -> bool:
    return code in effective_permissions(user)


def scope_of(user: User, code: str) -> str | None:
    return effective_permissions(user).get(code)


def team_member_ids(user: User) -> set[uuid.UUID]:
    """Users sharing at least one team with ``user`` (including ``user``)."""
    team_ids = TeamMembership.objects.filter(user=user).values_list("team_id", flat=True)
    ids = set(TeamMembership.objects.filter(team_id__in=team_ids).values_list("user_id", flat=True))
    ids.add(user.pk)
    return ids


def scope_queryset(
    qs: QuerySet[Any],
    user: User,
    code: str,
    *,
    owner_field: str,
    assignee_field: str | None = None,
) -> QuerySet[Any]:
    """Restrict ``qs`` to the rows ``user`` may act on for permission ``code``.

    * all      -> every row of the tenant (RLS/managers already limit to the tenant)
    * team     -> rows owned by members of the user's teams
    * assigned -> rows assigned to the user, plus their own
    * own      -> rows owned by the user
    * none     -> no rows
    """
    scope = scope_of(user, code)
    if scope == DataScope.ALL:
        return qs
    own = Q(**{owner_field: user.pk})
    if scope == DataScope.TEAM:
        return qs.filter(Q(**{f"{owner_field}__in": team_member_ids(user)}) | own)
    if scope == DataScope.ASSIGNED:
        assigned = Q(**{assignee_field: user.pk}) if assignee_field else Q(pk__in=[])
        return qs.filter(assigned | own)
    if scope == DataScope.OWN:
        return qs.filter(own)
    return qs.none()
