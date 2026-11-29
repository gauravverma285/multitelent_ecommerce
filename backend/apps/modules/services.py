from __future__ import annotations

from django.core.cache import cache

from apps.modules.models import Module, TenantModule
from apps.modules.registry import MODULES
from apps.tenancy.models import Tenant
from core.cache import tenant_key
from core.tenant_context import require_tenant_id, rls_bypass, tenant_context

_TTL = 300


def sync_modules() -> None:
    with rls_bypass():
        codes = set()
        for d in MODULES:
            codes.add(d.code)
            Module.objects.update_or_create(
                code=d.code,
                defaults={
                    "name": d.name,
                    "description": d.description,
                    "is_core": d.is_core,
                    "default_enabled": d.default_enabled,
                    "is_active": True,
                },
            )
        Module.objects.exclude(code__in=codes).update(is_active=False)


def initialise_tenant_modules(tenant: Tenant) -> None:
    with tenant_context(tenant):
        for module in Module.objects.filter(is_active=True):
            TenantModule.objects.get_or_create(
                module=module, defaults={"enabled": module.is_core or module.default_enabled}
            )
        cache.delete(tenant_key("modules", "enabled", tenant_id=tenant.pk))


def enabled_module_codes() -> frozenset[str]:
    """Modules enabled for the current tenant (core modules are always on)."""
    key = tenant_key("modules", "enabled", tenant_id=require_tenant_id())
    cached = cache.get(key)
    if cached is not None:
        return frozenset(cached)
    codes = set(Module.objects.filter(is_active=True, is_core=True).values_list("code", flat=True))
    codes |= set(
        TenantModule.objects.filter(enabled=True, module__is_active=True).values_list(
            "module__code", flat=True
        )
    )
    cache.set(key, sorted(codes), _TTL)
    return frozenset(codes)


def is_module_enabled(code: str) -> bool:
    return code in enabled_module_codes()


def set_module_enabled(code: str, enabled: bool) -> TenantModule:
    module = Module.objects.get(code=code, is_active=True)
    if module.is_core and not enabled:
        raise ValueError("Core modules cannot be disabled.")
    tm, _ = TenantModule.objects.update_or_create(module=module, defaults={"enabled": enabled})
    cache.delete(tenant_key("modules", "enabled"))
    return tm
