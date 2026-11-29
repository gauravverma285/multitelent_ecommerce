"""Feature modules / flags.

``Module`` is the global catalog (synced from ``apps.modules.registry``).
``TenantModule`` records whether a tenant has a module enabled. Subscription
plan entitlements (Phase 2) will gate *which* modules a tenant may enable.
"""

from django.db import models

from core.models import TenantOwnedModel, TimeStampedModel, UUIDModel


class Module(UUIDModel, TimeStampedModel):
    code = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=255, blank=True)
    # Core modules are always on and cannot be disabled by a tenant.
    is_core = models.BooleanField(default=False)
    default_enabled = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "modules_module"

    def __str__(self) -> str:
        return self.code


class TenantModule(TenantOwnedModel):
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name="+")
    enabled = models.BooleanField(default=False)
    config = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "modules_tenant_module"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "module"], name="uniq_tenant_module")
        ]
