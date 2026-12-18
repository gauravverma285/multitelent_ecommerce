from __future__ import annotations

from celery import shared_task

from core.tasks import TenantTask


@shared_task(base=TenantTask, bind=True, max_retries=5, default_retry_delay=60)
def send_payout(self, *, tenant_id: str, payout_id: str) -> str:  # type: ignore[no-untyped-def]
    """Send one approved payout to RazorpayX. Network errors and RazorpayX outages are retried
    with the same idempotency key (1, 2, 4, 8, 16 minutes); after the last attempt the payout
    stays approved with a note, and staff can retry it."""
    from apps.marketplace import payouts

    final = self.request.retries >= self.max_retries
    try:
        return payouts.send(payout_id, final=final)
    except payouts.RetryLater as exc:
        raise self.retry(exc=exc, countdown=60 * 2**self.request.retries) from exc


@shared_task
def poll_razorpayx_payouts() -> int:
    """Hourly (Celery beat): ask RazorpayX about payouts still processing after 30 minutes, in
    every store. Webhooks make most of these no-ops."""
    from apps.marketplace import payouts
    from apps.marketplace.models import Payout
    from apps.tenancy.models import Tenant
    from core.tenant_context import rls_bypass, tenant_context

    with rls_bypass():
        tenant_ids = set(
            Payout.objects.filter(
                status=Payout.Status.PROCESSING, method=Payout.Method.RAZORPAYX
            ).values_list("tenant_id", flat=True)
        )
        tenants = list(Tenant.objects.filter(pk__in=tenant_ids, status=Tenant.Status.ACTIVE))
    done = 0
    for tenant in tenants:
        with tenant_context(tenant):
            done += payouts.poll_open()
    return done
