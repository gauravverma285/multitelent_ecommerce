from __future__ import annotations

import structlog
from celery import shared_task

log = structlog.get_logger(__name__)


@shared_task
def fetch_razorpay_settlements() -> int:
    """Daily (Celery beat): fetch the last three days of Razorpay settlement recon for every
    active store with Razorpay keys. A store's failure is saved on its settings and does not stop
    the others."""
    from apps.payments.models import PaymentSettings
    from apps.payments.recon import ReconError, fetch_recent
    from apps.tenancy.models import Tenant
    from core.tenant_context import rls_bypass, tenant_context

    with rls_bypass():
        tenant_ids = set(
            PaymentSettings.objects.filter(razorpay_enabled=True)
            .exclude(razorpay_key_id="")
            .exclude(razorpay_key_secret_enc="")
            .values_list("tenant_id", flat=True)
        )
        tenants = list(Tenant.objects.filter(pk__in=tenant_ids, status=Tenant.Status.ACTIVE))
    done = 0
    for tenant in tenants:
        with tenant_context(tenant):
            try:
                done += fetch_recent()
            except ReconError as exc:
                log.warning("settlements.fetch_failed", tenant_id=str(tenant.pk), error=exc.detail)
    return done
