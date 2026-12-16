"""Customer-owned data: address book and wishlist. Tenant-owned (RLS) and customer-scoped."""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from core.models import TenantOwnedModel


class Address(TenantOwnedModel):
    customer = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="addresses"
    )
    label = models.CharField(max_length=40, blank=True)  # "Home", "Work"
    full_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20)
    line1 = models.CharField(max_length=200)
    line2 = models.CharField(max_length=200, blank=True)
    landmark = models.CharField(max_length=120, blank=True)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=12)
    country = models.CharField(max_length=2, default="IN")
    is_default_shipping = models.BooleanField(default=False)
    is_default_billing = models.BooleanField(default=False)

    class Meta:
        db_table = "customers_address"
        ordering = ["-is_default_shipping", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["customer"],
                condition=Q(is_default_shipping=True),
                name="one_default_shipping_address",
            ),
            models.UniqueConstraint(
                fields=["customer"],
                condition=Q(is_default_billing=True),
                name="one_default_billing_address",
            ),
        ]


class WishlistItem(TenantOwnedModel):
    customer = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="wishlist_items"
    )
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.CASCADE, related_name="wishlisted_by"
    )

    class Meta:
        db_table = "customers_wishlist_item"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["customer", "product"], name="uniq_wishlist_product")
        ]


class RecentlyViewed(TenantOwnedModel):
    """Products a signed-in customer looked at, newest first (capped per customer)."""

    customer = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="recently_viewed"
    )
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="+")
    viewed_at = models.DateTimeField()

    class Meta:
        db_table = "customers_recently_viewed"
        ordering = ["-viewed_at"]
        constraints = [
            models.UniqueConstraint(fields=["customer", "product"], name="uniq_recently_viewed")
        ]
        indexes = [models.Index(fields=["customer", "-viewed_at"], name="recent_by_customer")]
