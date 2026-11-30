"""Coupons and automatic promotions (master prompt §16), plus abandoned-cart reminders.

A ``Coupon`` with a code is entered by the shopper; one without a code and ``auto_apply`` is an
automatic promotion (flash sale when it has an end date and ``show_badge``). One offer applies per
order. Discounts are computed on the server only (``services.evaluate``) and snapshotted on the
order and on each order line, so refunds, invoices and marketplace commission use what the
customer actually paid. Tenant-owned with RLS (migration 0002)."""

from __future__ import annotations

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import F, Q

from core.models import TenantOwnedModel


class Coupon(TenantOwnedModel):
    class Kind(models.TextChoices):
        PERCENTAGE = "percentage", "Percentage off"
        FIXED = "fixed", "Fixed amount off"
        FREE_SHIPPING = "free_shipping", "Free shipping"
        BUY_X_GET_Y = "buy_x_get_y", "Buy X get Y"

    class AppliesTo(models.TextChoices):
        ALL = "all", "Whole cart"
        CATEGORIES = "categories", "Categories"
        PRODUCTS = "products", "Products"
        SELLERS = "sellers", "Sellers"

    # Blank code = automatic promotion (must be auto_apply). Codes are stored upper-case.
    code = models.CharField(max_length=40, blank=True)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=300, blank=True)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    # percentage: 0-100; fixed: amount; buy_x_get_y: % off the "get" units (100 = free).
    value = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    buy_quantity = models.PositiveSmallIntegerField(null=True, blank=True)
    get_quantity = models.PositiveSmallIntegerField(null=True, blank=True)
    applies_to = models.CharField(max_length=12, choices=AppliesTo.choices, default="all")
    category_ids = ArrayField(models.UUIDField(), default=list, blank=True)
    product_ids = ArrayField(models.UUIDField(), default=list, blank=True)
    seller_ids = ArrayField(models.UUIDField(), default=list, blank=True)
    customer_ids = ArrayField(models.UUIDField(), default=list, blank=True)  # customer-specific
    first_order_only = models.BooleanField(default=False)
    min_subtotal = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    max_discount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    usage_limit = models.PositiveIntegerField(null=True, blank=True)
    per_customer_limit = models.PositiveIntegerField(null=True, blank=True)
    times_used = models.PositiveIntegerField(default=0)
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    auto_apply = models.BooleanField(default=False)
    show_badge = models.BooleanField(default=False)  # sale badge on product cards (flash sales)
    is_active = models.BooleanField(default=True)
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "promotions_coupon"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "code"], condition=~Q(code=""), name="uniq_coupon_code"
            ),
            models.CheckConstraint(
                condition=~Q(code="") | Q(auto_apply=True), name="coupon_code_or_automatic"
            ),
            models.CheckConstraint(condition=Q(value__gte=0), name="coupon_value_non_negative"),
            models.CheckConstraint(
                condition=~Q(kind="percentage") | Q(value__lte=100), name="coupon_percentage_max"
            ),
            models.CheckConstraint(
                condition=~Q(kind="buy_x_get_y")
                | (Q(buy_quantity__gte=1) & Q(get_quantity__gte=1) & Q(value__lte=100)),
                name="coupon_bxgy_quantities",
            ),
            models.CheckConstraint(
                condition=Q(usage_limit__isnull=True) | Q(times_used__lte=F("usage_limit")),
                name="coupon_within_usage_limit",
            ),
            models.CheckConstraint(
                condition=Q(starts_at__isnull=True)
                | Q(ends_at__isnull=True)
                | Q(ends_at__gt=F("starts_at")),
                name="coupon_dates_ordered",
            ),
        ]
        indexes = [models.Index(fields=["tenant", "auto_apply", "is_active"])]

    def __str__(self) -> str:
        return self.code or self.name


class CouponRedemption(TenantOwnedModel):
    """One per order that used an offer. Removed (and the usage count released) on cancellation."""

    coupon = models.ForeignKey(Coupon, on_delete=models.PROTECT, related_name="redemptions")
    order = models.OneToOneField(
        "orders.Order", on_delete=models.CASCADE, related_name="coupon_redemption"
    )
    customer = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    discount = models.DecimalField(max_digits=12, decimal_places=2)
    shipping_discount = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        db_table = "promotions_coupon_redemption"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "coupon", "customer"])]


class MarketingSettings(TenantOwnedModel):
    abandoned_cart_enabled = models.BooleanField(default=False)
    abandoned_cart_hours = models.PositiveSmallIntegerField(default=4)

    class Meta:
        db_table = "promotions_settings"
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_marketing_settings")]


class CartReminder(TenantOwnedModel):
    """One reminder per idle cart (re-armed when the cart changes again)."""

    cart = models.OneToOneField("orders.Cart", on_delete=models.CASCADE, related_name="reminder")
    cart_updated_at = models.DateTimeField()  # the cart state the reminder was sent for
    sent_at = models.DateTimeField()

    class Meta:
        db_table = "promotions_cart_reminder"


class MarketingOptOut(TenantOwnedModel):
    """Customers who unsubscribed from marketing reminders (one-click link in the email)."""

    customer = models.OneToOneField(
        "accounts.User", on_delete=models.CASCADE, related_name="marketing_opt_out"
    )

    class Meta:
        db_table = "promotions_opt_out"
