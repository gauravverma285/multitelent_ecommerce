from __future__ import annotations

from typing import Any

from django.core.exceptions import ImproperlyConfigured
from rest_framework import permissions
from rest_framework.request import Request

from apps.modules.registry import MODULES
from apps.modules.services import is_module_enabled


def RequiresModule(code: str) -> type[permissions.BasePermission]:
    if code not in {m.code for m in MODULES}:
        raise ImproperlyConfigured(f"Unknown module '{code}'.")

    class _RequiresModule(permissions.BasePermission):
        message = "This feature is not enabled for this store."

        def has_permission(self, request: Request, view: Any) -> bool:
            if getattr(request._request, "tenant", None) is None:
                return False
            return is_module_enabled(code)

    _RequiresModule.__name__ = f"RequiresModule[{code}]"
    return _RequiresModule
