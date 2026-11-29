"""Subscription plans and tenant subscriptions.

Plans are a global catalog. A tenant has at most one *current* subscription
(trialing / active / past_due); history rows are kept. Payment collection is
not part of Phase 2 — subscriptions are managed by platform staff.
"""

from __future__ import annotations

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from core.models import TenantOwnedModel, TimeStampedModel, UUIDModel


class Plan(UUIDModel, TimeStampedModel):
    class Interval(models.TextChoices):
        MONTH = "month", "Monthly"
        YEAR = "year", "Yearly"

    code = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=500, blank=True)
    # Minor currency units (paise / cents) to avoid floating point.
    price_minor = models.BigIntegerField(default=0, validators=[MinValueValidator(0)])
    currency = models.CharField(max_length=3, default="INR")
    interval = models.CharField(max_length=8, choices=Interval.choices, default=Interval.MONTH)
    trial_days = models.PositiveSmallIntegerField(default=0)
    # NULL = unlimited.
    max_staff = models.PositiveIntegerField(null=True, blank=True)
    max_products = models.PositiveIntegerField(null=True, blank=True)
    max_storage_mb = models.PositiveIntegerField(null=True, blank=True)
    modules = models.ManyToManyField("modules.Module", blank=True, related_name="plans")
    is_active = models.BooleanField(default=True)
    is_public = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "subscriptions_plan"
        ordering = ["sort_order", "price_minor"]
        constraints = [
            models.CheckConstraint(condition=Q(price_minor__gte=0), name="plan_price_non_negative"),
            models.CheckConstraint(
                condition=Q(currency__regex=r"^[A-Z]{3}$"), name="plan_currency_iso4217"
            ),
        ]

    def __str__(self) -> str:
        return self.code

    @property
    def monthly_price_minor(self) -> int:
        return self.price_minor if self.interval == self.Interval.MONTH else self.price_minor // 12


CURRENT_STATUSES = ("trialing", "active", "past_due")


class Subscription(TenantOwnedModel):
    class Status(models.TextChoices):
        TRIALING = "trialing", "Trialing"
        ACTIVE = "active", "Active"
        PAST_DUE = "past_due", "Past due"
        CANCELLED = "cancelled", "Cancelled"
        EXPIRED = "expired", "Expired"

    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=12, choices=Status.choices)
    started_at = models.DateTimeField()
    trial_ends_at = models.DateTimeField(null=True, blank=True)
    current_period_start = models.DateTimeField()
    current_period_end = models.DateTimeField()
    cancel_at_period_end = models.BooleanField(default=False)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "subscriptions_subscription"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant"],
                condition=Q(status__in=CURRENT_STATUSES),
                name="one_current_subscription_per_tenant",
            ),
            models.CheckConstraint(
                condition=Q(current_period_end__gt=models.F("current_period_start")),
                name="subscription_period_positive",
            ),
        ]
        indexes = [models.Index(fields=["tenant", "status"])]

    @property
    def is_current(self) -> bool:
        return self.status in CURRENT_STATUSES
