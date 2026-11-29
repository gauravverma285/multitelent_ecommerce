"""Permission resolution (read side).

Effective permissions are cached per ``(tenant, user, token_version,
rbac_version)``. Any role/grant change bumps the tenant's ``rbac_version``,
so stale permission sets are never served.
"""

from __future__ import annotations

import uuid

from django.core.cache import cache

from apps.accounts.models import User
from apps.rbac.models import SCOPE_RANK, PermissionLevel, RolePermission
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
    cache.set(key, result, _TTL)
    return result


def has_permission(user: User, code: str) -> bool:
    return code in effective_permissions(user)
