"""Referrals (Phase 14, module ``referrals``).

A customer shares their code (``ReferralCode``). A friend who signs up with it gets a welcome
reward once their email is verified; the referrer is rewarded once the friend's first order
has been delivered and its return window has passed. Every refusal keeps its reason.
"""

from __future__ import annotations

from decimal import Decimal

from django.db import models
from django.db.models import Q

from core.models import TenantOwnedModel


class Reward(models.TextChoices):
    NONE = "none", "Nothing"
    PERCENT = "percent", "Percent off (coupon)"
    AMOUNT = "amount", "Amount off (coupon)"
    POINTS = "points", "Loyalty points"


class ReferralSettings(TenantOwnedModel):
    friend_reward = models.CharField(max_length=10, choices=Reward.choices, default=Reward.PERCENT)
    friend_reward_value = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("10")
    )
    #: The friend's coupon needs an order of at least this much (items).
    friend_min_order = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("500"))
    referrer_reward = models.CharField(max_length=10, choices=Reward.choices, default=Reward.AMOUNT)
    referrer_reward_value = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("100")
    )
    #: The friend's first order must be worth at least this much (items, before discounts).
    min_order_value = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("500"))
    monthly_cap = models.PositiveSmallIntegerField(default=10)
    review_required = models.BooleanField(default=False)
    #: Days a reward coupon can be used.
    coupon_days = models.PositiveSmallIntegerField(default=60)

    class Meta:
        db_table = "referral_settings"
        constraints = [
            models.UniqueConstraint(fields=["tenant"], name="one_referral_settings"),
            models.CheckConstraint(
                condition=Q(friend_reward_value__gte=0) & Q(referrer_reward_value__gte=0),
                name="referral_values_non_negative",
            ),
        ]


class ReferralCode(TenantOwnedModel):
    customer = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="referral_codes"
    )
    code = models.CharField(max_length=12)

    class Meta:
        db_table = "referral_code"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "customer"], name="one_referral_code"),
            models.UniqueConstraint(fields=["tenant", "code"], name="uniq_referral_code"),
        ]


class Referral(TenantOwnedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for the first order"
        QUALIFYING = "qualifying", "Waiting for the return window"
        REVIEW = "review", "Waiting for review"
        REWARDED = "rewarded", "Rewarded"
        REFUSED = "refused", "Refused"

    referrer = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="referrals_made"
    )
    friend = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="referrals_received"
    )
    code = models.CharField(max_length=12)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    reason = models.CharField(max_length=200, blank=True)  # why it was refused
    order = models.ForeignKey(
        "orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    available_at = models.DateTimeField(null=True, blank=True)  # end of the return window
    friend_coupon = models.ForeignKey(
        "promotions.Coupon", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    friend_points = models.PositiveIntegerField(default=0)
    friend_rewarded_at = models.DateTimeField(null=True, blank=True)
    referrer_coupon = models.ForeignKey(
        "promotions.Coupon", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    referrer_points = models.PositiveIntegerField(default=0)
    rewarded_at = models.DateTimeField(null=True, blank=True)
    decided_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "referral"
        ordering = ["-created_at"]
        constraints = [
            # One referral per friend.
            models.UniqueConstraint(fields=["tenant", "friend"], name="one_referral_per_friend"),
        ]
        indexes = [
            models.Index(fields=["tenant", "status", "available_at"]),
            models.Index(fields=["referrer", "rewarded_at"]),
        ]
