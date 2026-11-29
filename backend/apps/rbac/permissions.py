"""DRF permission classes backed by dynamic RBAC.

permission_classes = [IsRealmPrincipal, HasPermission("staff.user.view")]
"""

from __future__ import annotations

from typing import Any

from django.core.exceptions import ImproperlyConfigured
from rest_framework import permissions
from rest_framework.request import Request

from apps.rbac import registry
from apps.rbac.selectors import has_permission


def HasPermission(code: str) -> type[permissions.BasePermission]:
    """Build a permission class requiring ``code``.

    Platform codes are only honoured for platform staff, tenant codes only for
    tenant users (enforced by permission level filtering in the selector).
    """
    if registry.get(code) is None:
        # Fail at import time: a typo must never silently deny or allow.
        raise ImproperlyConfigured(f"Unknown permission code '{code}'.")

    class _HasPermission(permissions.BasePermission):
        message = "You do not have permission to perform this action."
        code_required = code

        def has_permission(self, request: Request, view: Any) -> bool:
            user = request.user
            return bool(user and user.is_authenticated and has_permission(user, code))

    _HasPermission.__name__ = f"HasPermission[{code}]"
    return _HasPermission
