"""Execution context for tenant isolation.

Every unit of work (HTTP request, Celery task, management command) runs in
exactly one of these modes:

* ``NONE``     - no context. Tenant-owned queries raise; RLS returns no rows.
* ``TENANT``   - bound to one tenant. ORM and RLS both restrict to that tenant.
* ``PLATFORM`` - console / platform-owner context. Only platform rows
                 (``tenant_id IS NULL``) of nullable-tenant tables are visible.
* ``BYPASS``   - explicit cross-tenant access for platform services, data
                 migrations and catalog sync. Must be entered deliberately via
                 :func:`rls_bypass` and is audited by code review.

The mode is held in a ``ContextVar`` (async/thread safe) and mirrored into the
PostgreSQL session with ``set_config(..., is_local => true)`` inside a
transaction, so the database enforces it with Row Level Security and the value
can never leak into the next use of a pooled connection.
"""

from __future__ import annotations

import enum
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db import connection, transaction

if TYPE_CHECKING:
    from apps.tenancy.models import Tenant


class Mode(enum.StrEnum):
    NONE = "none"
    TENANT = "tenant"
    PLATFORM = "platform"
    BYPASS = "bypass"


@dataclass(frozen=True, slots=True)
class ExecutionContext:
    mode: Mode
    tenant_id: uuid.UUID | None = None
    tenant: Tenant | None = None


_NO_CONTEXT = ExecutionContext(mode=Mode.NONE)
_current: ContextVar[ExecutionContext] = ContextVar("execution_context", default=_NO_CONTEXT)


class TenantContextError(RuntimeError):
    """Raised when tenant-owned data is accessed without a valid context."""


class CrossTenantWriteError(TenantContextError):
    """Raised when code tries to write a row belonging to another tenant."""


# ---------------------------------------------------------------------------
# Accessors
# ---------------------------------------------------------------------------
def get_context() -> ExecutionContext:
    return _current.get()


def current_mode() -> Mode:
    return _current.get().mode


def current_tenant() -> Tenant | None:
    return _current.get().tenant


def current_tenant_id() -> uuid.UUID | None:
    return _current.get().tenant_id


def require_tenant_id() -> uuid.UUID:
    ctx = _current.get()
    if ctx.mode is not Mode.TENANT or ctx.tenant_id is None:
        raise TenantContextError("A tenant context is required for this operation.")
    return ctx.tenant_id


# ---------------------------------------------------------------------------
# Database mirroring
# ---------------------------------------------------------------------------
def _apply_db_settings(ctx: ExecutionContext) -> None:
    """Mirror ``ctx`` into transaction-local PostgreSQL settings."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('app.tenant_id', %s, true),"
            " set_config('app.platform', %s, true),"
            " set_config('app.rls_bypass', %s, true)",
            [
                str(ctx.tenant_id) if ctx.mode is Mode.TENANT else "",
                "on" if ctx.mode is Mode.PLATFORM else "off",
                "on" if ctx.mode is Mode.BYPASS else "off",
            ],
        )


@contextmanager
def _enter(ctx: ExecutionContext) -> Iterator[ExecutionContext]:
    previous = _current.get()
    token = _current.set(ctx)
    try:
        with transaction.atomic():
            _apply_db_settings(ctx)
            yield ctx
            # Reached only on success. Transaction-local settings survive
            # RELEASE SAVEPOINT, so a nested context must restore the outer
            # one explicitly. On error the savepoint rollback reverts them.
            if not connection.needs_rollback:
                _apply_db_settings(previous)
    finally:
        _current.reset(token)


@contextmanager
def tenant_context(tenant: Tenant) -> Iterator[ExecutionContext]:
    """Run the enclosed block as ``tenant``. Opens (or nests) a transaction."""
    if tenant is None or tenant.pk is None:
        raise TenantContextError("tenant_context() requires a saved Tenant.")
    with _enter(ExecutionContext(mode=Mode.TENANT, tenant_id=tenant.pk, tenant=tenant)) as ctx:
        yield ctx


@contextmanager
def platform_context() -> Iterator[ExecutionContext]:
    """Run the enclosed block in the platform-owner context."""
    with _enter(ExecutionContext(mode=Mode.PLATFORM)) as ctx:
        yield ctx


@contextmanager
def rls_bypass() -> Iterator[ExecutionContext]:
    """Cross-tenant access. Use only from platform services and maintenance code."""
    with _enter(ExecutionContext(mode=Mode.BYPASS)) as ctx:
        yield ctx


@contextmanager
def no_context() -> Iterator[ExecutionContext]:
    """Explicitly clear any context (used by tests to prove fail-closed behaviour)."""
    with _enter(_NO_CONTEXT) as ctx:
        yield ctx
