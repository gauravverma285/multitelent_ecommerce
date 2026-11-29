"""Code-defined permission catalog.

Each app declares its permissions in ``<app>/rbac_permissions.py``::

    from apps.rbac.registry import tenant_permission
    tenant_permission("catalog", "product", "create", "Create products")

Codes are ``{module}.{resource}.{action}``. ``sync_permissions`` (also run on
post_migrate) upserts them into ``rbac_permission``.
"""

from __future__ import annotations

from dataclasses import dataclass

ACTIONS = frozenset(
    {
        "view",
        "create",
        "edit",
        "delete",
        "approve",
        "export",
        "import",
        "publish",
        "refund",
        "manage_settings",
    }
)


@dataclass(frozen=True, slots=True)
class PermissionDef:
    code: str
    level: str  # "platform" | "tenant"
    module_code: str
    resource: str
    action: str
    description: str


_REGISTRY: dict[str, PermissionDef] = {}


def _register(level: str, module: str, resource: str, action: str, description: str) -> str:
    if action not in ACTIONS:
        raise ValueError(f"Unknown permission action '{action}'.")
    code = f"{module}.{resource}.{action}"
    existing = _REGISTRY.get(code)
    if existing and existing.level != level:
        raise ValueError(f"Permission '{code}' registered at two levels.")
    _REGISTRY[code] = PermissionDef(code, level, module, resource, action, description)
    return code


def platform_permission(module: str, resource: str, action: str, description: str = "") -> str:
    return _register("platform", module, resource, action, description)


def tenant_permission(module: str, resource: str, action: str, description: str = "") -> str:
    return _register("tenant", module, resource, action, description)


def all_permissions() -> dict[str, PermissionDef]:
    return dict(_REGISTRY)


def get(code: str) -> PermissionDef | None:
    return _REGISTRY.get(code)
