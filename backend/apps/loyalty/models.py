"""Loyalty points (Phase 14, module ``loyalty``).

Points live in an append-only ledger (``PointsEntry``). ``LoyaltyAccount.balance`` is the sum of
the posted entries and is only changed under the account's row lock, by ``apps.loyalty.services``.

Earned points are kept as lots: each posted earn, bonus, restore or positive adjustment remembers
how many of its points are still unused (``remaining``) and when they expire. Spending, expiring
and taking points back use the oldest lots first, so the balance always equals the sum of the
unused parts of the lots.
"""

from __future__ import annotations

from decimal import Decimal

from django.db import models
from django.db.models import Q

from core.models import TenantOwnedModel


class LoyaltySettings(TenantOwnedModel):
    #: Points earned for every ₹100 paid for items (decimals allowed, rounded down per order).
    points_per_100 = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("1.00"))
    first_order_bonus = models.PositiveIntegerField(default=0)
    signup_bonus = models.PositiveIntegerField(default=0)
    #: What one point is worth when redeemed, in rupees.
    point_value = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("1.00"))
    min_redeem_points = models.PositiveIntegerField(default=100)
    #: The most of an order's items (after coupons) that points may pay, in percent.
    max_redeem_percent = models.PositiveSmallIntegerField(default=50)
    #: Months until earned points expire; 0 = never.
    expiry_months = models.PositiveSmallIntegerField(default=12)

    class Meta:
        db_table = "loyalty_settings"
        constraints = [
            models.UniqueConstraint(fields=["tenant"], name="one_loyalty_settings"),
            models.CheckConstraint(
                condition=Q(points_per_100__gte=0), name="loyalty_rate_non_negative"
            ),
            models.CheckConstraint(condition=Q(point_value__gt=0), name="loyalty_value_positive"),
            models.CheckConstraint(
                condition=Q(max_redeem_percent__lte=100), name="loyalty_percent_max_100"
            ),
        ]


class LoyaltyAccount(TenantOwnedModel):
    customer = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="loyalty_accounts"
    )
    balance = models.IntegerField(default=0)  # points that can be spent now
    pending = models.IntegerField(default=0)  # earned, waiting for the return window

    class Meta:
        db_table = "loyalty_account"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "customer"], name="uniq_loyalty_customer"),
            models.CheckConstraint(
                condition=Q(balance__gte=0), name="loyalty_balance_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(pending__gte=0), name="loyalty_pending_non_negative"
            ),
        ]


class PointsEntry(TenantOwnedModel):
    class Kind(models.TextChoices):
        EARN = "earn", "Earned on an order"
        BONUS = "bonus", "Bonus"
        REDEEM = "redeem", "Spent on an order"
        RESTORE = "restore", "Given back"
        EXPIRE = "expire", "Expired"
        ADJUST = "adjust", "Adjusted by the store"
        REVERSE = "reverse", "Taken back (refund)"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"  # waits for available_at (return window)
        POSTED = "posted", "Posted"
        CANCELLED = "cancelled", "Cancelled"  # pending points dropped (cancel / full refund)

    account = models.ForeignKey(LoyaltyAccount, on_delete=models.CASCADE, related_name="entries")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.POSTED)
    points = models.IntegerField()  # signed: + adds to the balance, - takes from it
    order = models.ForeignKey(
        "orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    #: Which bonus (``first_order``, ``signup``); empty for other kinds.
    reason = models.CharField(max_length=20, blank=True)
    note = models.CharField(max_length=200, blank=True)
    available_at = models.DateTimeField(null=True, blank=True)  # pending entries only
    posted_at = models.DateTimeField(null=True, blank=True)
    # Lots (positive posted entries): unused points and their expiry.
    remaining = models.IntegerField(default=0)
    expires_at = models.DateTimeField(null=True, blank=True)
    expiry_notified_at = models.DateTimeField(null=True, blank=True)
    #: Points of this earn entry already taken back by refunds (posted earn entries).
    reversed_points = models.IntegerField(default=0)
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "loyalty_entry"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(remaining__gte=0), name="loyalty_remaining_ok"),
            models.CheckConstraint(
                condition=Q(reversed_points__gte=0), name="loyalty_reversed_non_negative"
            ),
            # One first-order bonus per customer and one earn entry per order.
            models.UniqueConstraint(
                fields=["account"],
                condition=Q(reason="first_order") & ~Q(status="cancelled"),
                name="uniq_loyalty_first_order_bonus",
            ),
            models.UniqueConstraint(
                fields=["account"],
                condition=Q(reason="signup"),
                name="uniq_loyalty_signup_bonus",
            ),
            models.UniqueConstraint(
                fields=["order"],
                condition=Q(kind="earn"),
                name="uniq_loyalty_earn_per_order",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "status", "available_at"]),
            models.Index(fields=["tenant", "expires_at"]),
            models.Index(fields=["account", "-created_at"]),
        ]
