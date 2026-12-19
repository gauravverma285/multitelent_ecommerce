"""Referral tasks: reward referrers once their friend's return window has passed."""

from __future__ import annotations

from celery import shared_task
from django.utils import timezone

from core.tasks import TenantTask


@shared_task(base=TenantTask, bind=True, max_retries=3, default_retry_delay=60)
def send_referral_reward_email(self, *, tenant_id: str, referral_id: str) -> None:  # type: ignore[no-untyped-def]
    """Tell the referrer about their reward."""
    from apps.referrals import services
    from core.tenant_context import current_tenant

    tenant = current_tenant()
    assert tenant is not None
    try:
        services.send_reward_email(tenant, referral_id)
    except Exception as exc:  # pragma: no cover - retried by Celery
        raise self.retry(exc=exc) from exc


@shared_task
def release_referral_rewards() -> int:
    """Hourly: referrals whose friend's return window has passed are rewarded (or reviewed)."""
    from apps.referrals import services
    from apps.referrals.models import Referral
    from apps.tenancy.models import Tenant
    from core.tenant_context import rls_bypass, tenant_context

    now = timezone.now()
    with rls_bypass():
        ids = set(
            Referral.objects.filter(
                status=Referral.Status.QUALIFYING, available_at__lte=now
            ).values_list("tenant_id", flat=True)
        )
        tenants = list(Tenant.objects.filter(pk__in=ids, status=Tenant.Status.ACTIVE))
    done = 0
    for tenant in tenants:
        with tenant_context(tenant):
            try:
                done += services.release_due(now)
            except Exception:  # one store must not stop the others; retried next hour
                services.log.exception("referral release failed tenant=%s", tenant.pk)
    return done
