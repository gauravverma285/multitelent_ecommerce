"""Fail-closed tenant-aware managers.

These are the first (ORM) layer of tenant isolation. PostgreSQL Row Level
Security is the second, independent layer. Code must never rely on only one.

Building a queryset outside a valid context is allowed (DRF and others build
querysets at import time), but *executing* it raises ``TenantContextError``.
"""

from __future__ import annotations

from typing import Any

from django.db import models

from core.tenant_context import Mode, TenantContextError, get_context


class TenantQuerySet(models.QuerySet):
    _context_error: str | None = None

    def _clone(self) -> TenantQuerySet:
        clone = super()._clone()
        clone._context_error = self._context_error
        return clone

    def _guard(self) -> None:
        if self._context_error:
            raise TenantContextError(self._context_error)

    def _fetch_all(self) -> None:
        self._guard()
        super()._fetch_all()

    def count(self) -> int:
        self._guard()
        return super().count()

    def exists(self) -> bool:
        self._guard()
        return super().exists()

    def aggregate(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self._guard()
        return super().aggregate(*args, **kwargs)

    def update(self, **kwargs: Any) -> int:
        self._guard()
        return super().update(**kwargs)

    def delete(self) -> tuple[int, dict[str, int]]:
        self._guard()
        return super().delete()

    def iterator(self, chunk_size: int | None = None) -> Any:
        self._guard()
        return super().iterator(chunk_size=chunk_size)

    def explain(self, *args: Any, **kwargs: Any) -> str:
        self._guard()
        return super().explain(*args, **kwargs)


def _violation(qs: TenantQuerySet, message: str) -> TenantQuerySet:
    qs = qs.none()
    qs._context_error = message
    return qs


class TenantManager(models.Manager.from_queryset(TenantQuerySet)):  # type: ignore[misc]
    """Default manager for models whose ``tenant`` is NOT NULL.

    * TENANT mode   -> filtered to the current tenant
    * BYPASS mode   -> unfiltered (explicit platform service code)
    * otherwise     -> executing the queryset raises TenantContextError
    """

    def get_queryset(self) -> models.QuerySet:
        qs = super().get_queryset()
        ctx = get_context()
        if ctx.mode is Mode.TENANT:
            return qs.filter(tenant_id=ctx.tenant_id)
        if ctx.mode is Mode.BYPASS:
            return qs
        return _violation(
            qs, f"{self.model.__name__} is tenant-owned and was queried in '{ctx.mode}' context."
        )


class TenantOptionalManager(models.Manager.from_queryset(TenantQuerySet)):  # type: ignore[misc]
    """Default manager for models whose ``tenant`` is nullable (NULL = platform row).

    * TENANT mode   -> rows of the current tenant only
    * PLATFORM mode -> platform rows only (tenant IS NULL)
    * BYPASS mode   -> unfiltered
    * NONE          -> executing the queryset raises TenantContextError
    """

    def get_queryset(self) -> models.QuerySet:
        qs = super().get_queryset()
        ctx = get_context()
        if ctx.mode is Mode.TENANT:
            return qs.filter(tenant_id=ctx.tenant_id)
        if ctx.mode is Mode.PLATFORM:
            return qs.filter(tenant__isnull=True)
        if ctx.mode is Mode.BYPASS:
            return qs
        return _violation(
            qs, f"{self.model.__name__} is tenant-scoped and was queried without a context."
        )
