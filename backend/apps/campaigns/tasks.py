"""Campaign tasks: start due campaigns and send batches within each store's hourly limit."""

from __future__ import annotations

from celery import shared_task
from django.utils import timezone


@shared_task
def send_campaigns() -> int:
    """Every minute: for each store with a campaign to start or sending, run ``process``."""
    from apps.campaigns import sending
    from apps.campaigns.models import Campaign
    from apps.tenancy.models import Tenant
    from core.tenant_context import rls_bypass, tenant_context

    now = timezone.now()
    with rls_bypass():
        ids = set(
            Campaign.objects.filter(status=Campaign.Status.SENDING).values_list(
                "tenant_id", flat=True
            )
        ) | set(
            Campaign.objects.filter(status=Campaign.Status.SCHEDULED, send_at__lte=now).values_list(
                "tenant_id", flat=True
            )
        )
        tenants = list(Tenant.objects.filter(pk__in=ids, status=Tenant.Status.ACTIVE))
    sent = 0
    for tenant in tenants:
        with tenant_context(tenant):
            try:
                sent += sending.process(now)
            except Exception:  # one store must not stop the others; retried next minute
                sending.log.exception("campaign sending failed tenant=%s", tenant.pk)
    return sent
