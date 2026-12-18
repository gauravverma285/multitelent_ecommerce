"""Loyalty beat tasks: post points after the return window, expire old points, warn customers."""

from __future__ import annotations

from typing import Any

from celery import shared_task
from django.db.models import Q
from django.utils import timezone


def _tenants(filter_q: Q) -> list[Any]:
    from apps.loyalty.models import PointsEntry
    from apps.tenancy.models import Tenant
    from core.tenant_context import rls_bypass

    with rls_bypass():
        ids = set(PointsEntry.objects.filter(filter_q).values_list("tenant_id", flat=True))
        return list(Tenant.objects.filter(pk__in=ids, status=Tenant.Status.ACTIVE))


@shared_task
def release_loyalty_points() -> int:
    """Hourly: pending points whose return window has passed become spendable."""
    from apps.loyalty import services
    from core.tenant_context import tenant_context

    now = timezone.now()
    done = 0
    for tenant in _tenants(Q(status="pending", available_at__lte=now)):
        with tenant_context(tenant):
            done += services.release_due(now)
    return done


@shared_task
def expire_loyalty_points() -> int:
    """Daily: expire unused points past their date, then warn about points expiring soon."""
    from datetime import timedelta

    from apps.loyalty import services
    from apps.tenancy.models import TenantDomain
    from core.tenant_context import tenant_context

    now = timezone.now()
    done = 0
    for tenant in _tenants(Q(status="posted", remaining__gt=0, expires_at__lte=now)):
        with tenant_context(tenant):
            done += services.expire_due(now)
    soon = now + timedelta(days=services.EXPIRY_NOTICE_DAYS)
    for tenant in _tenants(
        Q(
            status="posted",
            remaining__gt=0,
            expires_at__gt=now,
            expires_at__lte=soon,
            expiry_notified_at__isnull=True,
        )
    ):
        with tenant_context(tenant):
            domain = (
                TenantDomain.objects.filter(
                    tenant_id=tenant.pk,
                    is_primary=True,
                    verification_status=TenantDomain.Verification.VERIFIED,
                )
                .values_list("domain", flat=True)
                .first()
            )
            services.notify_expiring(tenant, domain, now)
    return done
