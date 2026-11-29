"""Tenant-aware Celery task base class.

Usage::

    @shared_task(base=TenantTask, bind=True)
    def send_welcome(self, *, tenant_id: str, user_id: str) -> None:
        ...  # runs inside tenant_context(tenant)

``tenant_id`` is a mandatory keyword argument. The tenant is re-loaded and its
status re-checked when the task runs, so a task queued before a suspension does
not run against a suspended tenant.
"""

from __future__ import annotations

from typing import Any

import structlog
from celery import Task

from core.tenant_context import TenantContextError, tenant_context

log = structlog.get_logger(__name__)


class TenantTask(Task):
    abstract = True
    #: Set False for tasks that must run for non-active tenants (e.g. cleanup).
    require_active_tenant = True

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        from apps.tenancy.models import Tenant

        tenant_id = kwargs.get("tenant_id")
        if not tenant_id:
            raise TenantContextError(f"{self.name} requires a tenant_id keyword argument.")
        tenant = Tenant.objects.filter(pk=tenant_id).first()
        if tenant is None:
            log.warning("tenant_task.tenant_missing", task=self.name, tenant_id=str(tenant_id))
            return None
        if self.require_active_tenant and not tenant.is_active:
            log.info("tenant_task.skipped_inactive", task=self.name, tenant_id=str(tenant_id))
            return None
        structlog.contextvars.bind_contextvars(tenant_id=str(tenant.pk))
        try:
            with tenant_context(tenant):
                return super().__call__(*args, **kwargs)
        finally:
            structlog.contextvars.unbind_contextvars("tenant_id")
