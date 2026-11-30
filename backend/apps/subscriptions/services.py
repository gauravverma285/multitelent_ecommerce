"""Subscription lifecycle and entitlements (platform services)."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import PrincipalType, User
from apps.audit import services as audit
from apps.modules.models import Module
from apps.subscriptions.models import CURRENT_STATUSES, Plan, Subscription
from apps.tenancy.models import Tenant
from core.cache import tenant_key
from core.tenant_context import rls_bypass, tenant_context


class SubscriptionError(ValueError):
    pass


def add_interval(start: datetime, interval: str) -> datetime:
    """Calendar-correct month/year addition (31 Jan + 1 month = 28/29 Feb)."""
    months = 1 if interval == Plan.Interval.MONTH else 12
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return start.replace(year=year, month=month, day=day)


def current_subscription(tenant: Tenant) -> Subscription | None:
    with rls_bypass():
        return (
            Subscription.objects.select_related("plan")
            .filter(tenant=tenant, status__in=CURRENT_STATUSES)
            .first()
        )


def _invalidate_entitlements(tenant: Tenant) -> None:
    cache.delete(tenant_key("modules", "enabled", tenant_id=tenant.pk))
    cache.delete(tenant_key("subscriptions", "entitled", tenant_id=tenant.pk))


@transaction.atomic
def assign_plan(
    tenant: Tenant, plan: Plan, *, with_trial: bool = True, actor: User | None = None
) -> Subscription:
    if not plan.is_active:
        raise SubscriptionError("This plan is not available.")
    now = timezone.now()
    with rls_bypass():
        previous = (
            Subscription.objects.select_for_update()
            .filter(tenant=tenant, status__in=CURRENT_STATUSES)
            .first()
        )
        if previous is not None:
            previous.status = Subscription.Status.CANCELLED
            previous.cancelled_at = now
            previous.save(update_fields=["status", "cancelled_at", "updated_at"])

        trial = with_trial and plan.trial_days > 0 and previous is None
        subscription = Subscription(
            tenant=tenant,
            plan=plan,
            status=Subscription.Status.TRIALING if trial else Subscription.Status.ACTIVE,
            started_at=now,
            trial_ends_at=now + timedelta(days=plan.trial_days) if trial else None,
            current_period_start=now,
            current_period_end=(
                now + timedelta(days=plan.trial_days) if trial else add_interval(now, plan.interval)
            ),
        )
        subscription.save()
        audit.record(
            "subscription.assigned",
            actor=actor,
            target=subscription,
            changes={
                "tenant": tenant.slug,
                "plan": plan.code,
                "previous_plan": previous.plan.code if previous else None,
                "status": subscription.status,
            },
        )
    _invalidate_entitlements(tenant)
    return subscription


@transaction.atomic
def cancel_subscription(
    tenant: Tenant, *, at_period_end: bool = True, actor: User | None = None
) -> Subscription:
    with rls_bypass():
        subscription = (
            Subscription.objects.select_for_update()
            .filter(tenant=tenant, status__in=CURRENT_STATUSES)
            .first()
        )
        if subscription is None:
            raise SubscriptionError("This tenant has no current subscription.")
        if at_period_end:
            subscription.cancel_at_period_end = True
            subscription.save(update_fields=["cancel_at_period_end", "updated_at"])
        else:
            subscription.status = Subscription.Status.CANCELLED
            subscription.cancelled_at = timezone.now()
            subscription.save(update_fields=["status", "cancelled_at", "updated_at"])
        audit.record(
            "subscription.cancelled",
            actor=actor,
            target=subscription,
            changes={"tenant": tenant.slug, "at_period_end": at_period_end},
        )
    _invalidate_entitlements(tenant)
    return subscription


def entitled_module_codes(tenant: Tenant) -> frozenset[str]:
    """Core modules plus the modules included in the tenant's current plan."""
    key = tenant_key("subscriptions", "entitled", tenant_id=tenant.pk)
    cached = cache.get(key)
    if cached is not None:
        return frozenset(cached)
    with rls_bypass():
        codes = set(
            Module.objects.filter(is_active=True, is_core=True).values_list("code", flat=True)
        )
        sub = (
            Subscription.objects.filter(tenant=tenant, status__in=CURRENT_STATUSES)
            .select_related("plan")
            .first()
        )
        if sub is not None:
            codes |= set(sub.plan.modules.filter(is_active=True).values_list("code", flat=True))
    cache.set(key, sorted(codes), 300)
    return frozenset(codes)


@dataclass(frozen=True, slots=True)
class UsageLine:
    resource: str
    used: int
    limit: int | None

    @property
    def exceeded(self) -> bool:
        return self.limit is not None and self.used > self.limit


def tenant_usage(tenant: Tenant) -> list[UsageLine]:
    """Current usage vs plan limits."""
    from django.db.models import Sum

    from apps.builder.models import MediaAsset
    from apps.catalog.models import Document, Product, ProductFile

    sub = current_subscription(tenant)
    plan = sub.plan if sub else None
    with tenant_context(tenant):
        staff = User.objects.filter(principal_type=PrincipalType.TENANT_STAFF).count()
        customers = User.objects.filter(principal_type=PrincipalType.CUSTOMER).count()
        products = Product.objects.count()
        stored = sum(
            m.objects.aggregate(n=Sum("size"))["n"] or 0
            for m in (MediaAsset, Document, ProductFile)
        )
    return [
        UsageLine("staff", staff, plan.max_staff if plan else None),
        UsageLine("customers", customers, None),
        UsageLine("products", products, plan.max_products if plan else None),
        UsageLine("storage_mb", -(-stored // (1024 * 1024)), plan.max_storage_mb if plan else None),
    ]
