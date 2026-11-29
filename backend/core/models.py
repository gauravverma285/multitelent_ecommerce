"""Abstract base models shared by every app."""

from __future__ import annotations

from typing import Any, ClassVar

from django.db import models

from core.ids import uuid7
from core.managers import TenantManager, TenantOptionalManager
from core.tenant_context import CrossTenantWriteError, Mode, TenantContextError, get_context


class UUIDModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)

    class Meta:
        abstract = True


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


def _assign_tenant_on_save(instance: models.Model, *, nullable: bool) -> None:
    ctx = get_context()
    tenant_id = instance.tenant_id  # type: ignore[attr-defined]
    if ctx.mode is Mode.TENANT:
        if tenant_id is None:
            instance.tenant_id = ctx.tenant_id  # type: ignore[attr-defined]
        elif tenant_id != ctx.tenant_id:
            raise CrossTenantWriteError(
                f"Refusing to save {type(instance).__name__} for another tenant."
            )
    elif ctx.mode is Mode.PLATFORM:
        if tenant_id is not None:
            raise CrossTenantWriteError(
                f"Platform context cannot write tenant-owned {type(instance).__name__}."
            )
        if not nullable:
            raise TenantContextError(f"{type(instance).__name__} requires a tenant.")
    elif ctx.mode is Mode.BYPASS:
        if tenant_id is None and not nullable:
            raise TenantContextError(f"{type(instance).__name__} requires a tenant.")
    else:
        raise TenantContextError(f"Cannot save {type(instance).__name__} without a context.")


class TenantOwnedModel(UUIDModel, TimeStampedModel):
    """Base for every record owned by exactly one tenant.

    Subclasses MUST enable RLS in their migration with
    ``core.db.rls.EnableTenantRLS``; tests/isolation verifies this.
    """

    tenant = models.ForeignKey(
        "tenancy.Tenant", on_delete=models.PROTECT, related_name="+", db_index=True
    )

    objects: ClassVar[TenantManager] = TenantManager()
    unscoped: ClassVar[models.Manager] = models.Manager()

    rls_nullable_tenant: ClassVar[bool] = False

    class Meta:
        abstract = True

    def save(self, *args: Any, **kwargs: Any) -> None:
        _assign_tenant_on_save(self, nullable=False)
        super().save(*args, **kwargs)


class TenantOptionalModel(UUIDModel, TimeStampedModel):
    """Base for records that belong to a tenant OR to the platform (tenant NULL)."""

    tenant = models.ForeignKey(
        "tenancy.Tenant",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        db_index=True,
    )

    objects: ClassVar[TenantOptionalManager] = TenantOptionalManager()
    unscoped: ClassVar[models.Manager] = models.Manager()

    rls_nullable_tenant: ClassVar[bool] = True

    class Meta:
        abstract = True

    def save(self, *args: Any, **kwargs: Any) -> None:
        _assign_tenant_on_save(self, nullable=True)
        super().save(*args, **kwargs)


def tenant_scoped_models() -> list[type[models.Model]]:
    """All concrete models that must be protected by RLS."""
    from django.apps import apps

    return [
        m
        for m in apps.get_models()
        if issubclass(m, TenantOwnedModel | TenantOptionalModel) and not m._meta.abstract
    ]
