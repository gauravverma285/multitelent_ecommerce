"""Multi-vendor marketplace: sellers, commission, seller sub-orders, earnings ledger, payouts,
seller reviews, and shipping zones (logistics). Tenant-owned with RLS (migration 0002).

The marketplace is OFF unless the store enables the ``multivendor`` module AND switches marketplace
mode on in its settings (master prompt: never activated automatically)."""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from core.models import TenantOwnedModel


class MarketplaceSettings(TenantOwnedModel):
    class CommissionType(models.TextChoices):
        PERCENTAGE = "percentage", "Percentage of the line"
        FIXED = "fixed", "Fixed amount per unit"

    enabled = models.BooleanField(default=False)
    require_product_approval = models.BooleanField(default=True)
    default_commission_type = models.CharField(
        max_length=10, choices=CommissionType.choices, default=CommissionType.PERCENTAGE
    )
    default_commission_value = models.DecimalField(max_digits=10, decimal_places=2, default=10)
    # Automatic payouts (Phase 13): the RazorpayX account to pay from (None: manual only), the
    # smallest balance worth proposing and the bank transfer mode for bank accounts.
    payout_account = models.ForeignKey(
        "integrations.IntegrationAccount",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    payout_minimum = models.DecimalField(max_digits=12, decimal_places=2, default=500)
    payout_mode = models.CharField(max_length=4, default="IMPS")  # IMPS or NEFT

    class Meta:
        db_table = "marketplace_settings"
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_marketplace_settings")]


class Seller(TenantOwnedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Application received"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        SUSPENDED = "suspended", "Suspended"

    user = models.OneToOneField(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="seller_profile",
    )
    location = models.OneToOneField(
        "inventory.Location",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="seller_profile",
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    slug = models.SlugField(max_length=80)
    business_name = models.CharField(max_length=150)
    display_name = models.CharField(max_length=80)
    description = models.TextField(blank=True, max_length=2000)
    contact_name = models.CharField(max_length=120)
    email = models.EmailField()
    phone = models.CharField(max_length=20)
    gstin = models.CharField(max_length=15, blank=True)
    pan = models.CharField(max_length=10)
    pickup_address = models.JSONField()
    # Set by the store (Phase 13): this seller's pickup location in the store's courier account,
    # used when the seller books through it.
    courier_pickup_location = models.CharField(max_length=100, blank=True)
    courier_pickup_postcode = models.CharField(max_length=6, blank=True)
    bank_account_name = models.CharField(max_length=120)
    bank_ifsc = models.CharField(max_length=11)
    # Fernet-encrypted (apps.payments.services.encrypt); only the last 4 digits are ever shown.
    bank_account_number_enc = models.TextField()
    bank_account_last4 = models.CharField(max_length=4)
    # Where automatic payouts go: the bank account above or a UPI id (Phase 13).
    payout_method = models.CharField(max_length=4, default="bank")  # bank or upi
    upi_id = models.CharField(max_length=100, blank=True)
    payout_details_changed_at = models.DateTimeField(null=True, blank=True)
    # RazorpayX contact and fund account, created on the first automatic payout. The fund key is
    # a hash of the account and details it was made for: new details get a new fund account.
    rzpx_contact_id = models.CharField(max_length=40, blank=True)
    rzpx_fund_account_id = models.CharField(max_length=40, blank=True)
    rzpx_fund_key = models.CharField(max_length=64, blank=True)
    rejection_reason = models.CharField(max_length=300, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "marketplace_seller"
        ordering = ["display_name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "slug"], name="uniq_seller_slug"),
            models.UniqueConstraint(fields=["tenant", "email"], name="uniq_seller_email"),
        ]

    def __str__(self) -> str:
        return self.display_name


class CommissionRule(TenantOwnedModel):
    """Most specific rule wins: product -> seller -> category (incl. ancestors) -> store default."""

    class Scope(models.TextChoices):
        PRODUCT = "product", "Product"
        SELLER = "seller", "Seller"
        CATEGORY = "category", "Category"

    scope = models.CharField(max_length=10, choices=Scope.choices)
    product = models.ForeignKey(
        "catalog.Product", null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    seller = models.ForeignKey(
        Seller, null=True, blank=True, on_delete=models.CASCADE, related_name="commission_rules"
    )
    category = models.ForeignKey(
        "catalog.Category", null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    commission_type = models.CharField(
        max_length=10, choices=MarketplaceSettings.CommissionType.choices
    )
    value = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        db_table = "marketplace_commission_rule"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(
                        scope="product",
                        product__isnull=False,
                        seller__isnull=True,
                        category__isnull=True,
                    )
                    | Q(
                        scope="seller",
                        seller__isnull=False,
                        product__isnull=True,
                        category__isnull=True,
                    )
                    | Q(
                        scope="category",
                        category__isnull=False,
                        product__isnull=True,
                        seller__isnull=True,
                    )
                ),
                name="commission_rule_target_matches_scope",
            ),
            models.CheckConstraint(condition=Q(value__gte=0), name="commission_value_non_negative"),
            models.UniqueConstraint(
                fields=["product"], condition=Q(scope="product"), name="one_rule_per_product"
            ),
            models.UniqueConstraint(
                fields=["seller"], condition=Q(scope="seller"), name="one_rule_per_seller"
            ),
            models.UniqueConstraint(
                fields=["category"], condition=Q(scope="category"), name="one_rule_per_category"
            ),
        ]


class SellerOrder(TenantOwnedModel):
    """One seller's part of a customer order."""

    class Status(models.TextChoices):
        AWAITING_PAYMENT = "awaiting_payment", "Awaiting payment"
        PENDING = "pending", "Waiting for the seller"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected by the seller"
        PACKED = "packed", "Packed"
        DISPATCHED = "dispatched", "Dispatched"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"

    order = models.ForeignKey(
        "orders.Order", on_delete=models.CASCADE, related_name="seller_orders"
    )
    seller = models.ForeignKey(Seller, on_delete=models.PROTECT, related_name="orders")
    number = models.CharField(max_length=30)
    status = models.CharField(max_length=20, choices=Status.choices)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    commission_total = models.DecimalField(max_digits=12, decimal_places=2)
    earning_total = models.DecimalField(max_digits=12, decimal_places=2)
    shipment = models.OneToOneField(
        "orders.Shipment", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    reject_reason = models.CharField(max_length=300, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "marketplace_seller_order"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["order", "seller"], name="one_seller_order_per_seller"),
            models.UniqueConstraint(fields=["tenant", "number"], name="uniq_seller_order_number"),
        ]


class LedgerEntry(TenantOwnedModel):
    """Seller money ledger. Balances are always sums of entries (never stored)."""

    class Kind(models.TextChoices):
        EARNING = "earning", "Sale earning"
        REVERSAL = "reversal", "Return / refund reversal"
        PAYOUT = "payout", "Payout"
        ADJUSTMENT = "adjustment", "Adjustment"

    seller = models.ForeignKey(Seller, on_delete=models.PROTECT, related_name="ledger")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)  # signed: + to the seller, - from
    available_at = models.DateTimeField()  # earnings are held until the return window closes
    seller_order = models.ForeignKey(
        SellerOrder, null=True, blank=True, on_delete=models.PROTECT, related_name="ledger"
    )
    reference = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=300, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)
    payout = models.ForeignKey(
        "Payout", null=True, blank=True, on_delete=models.PROTECT, related_name="ledger"
    )

    class Meta:
        db_table = "marketplace_ledger_entry"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "seller", "available_at"])]


class Payout(TenantOwnedModel):
    """Money sent to a seller. Manual payouts are recorded after the transfer (``processed``).
    RazorpayX payouts are proposed, approved by staff, then sent; the amount leaves the seller's
    available balance when proposed and comes back if the payout is cancelled, fails or is
    reversed."""

    class Method(models.TextChoices):
        MANUAL = "manual", "Recorded by hand"
        RAZORPAYX = "razorpayx", "RazorpayX"

    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        APPROVED = "approved", "Approved"
        PROCESSING = "processing", "Processing"
        PROCESSED = "processed", "Paid"
        REVERSED = "reversed", "Reversed"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    seller = models.ForeignKey(Seller, on_delete=models.PROTECT, related_name="payouts")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reference = models.CharField(max_length=60, blank=True)  # bank transfer UTR
    note = models.CharField(max_length=300, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.MANUAL)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PROCESSED)
    mode = models.CharField(max_length=4, blank=True)  # IMPS, NEFT or UPI
    account = models.ForeignKey(
        "integrations.IntegrationAccount",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    fund_account_id = models.CharField(max_length=40, blank=True)
    provider_payout_id = models.CharField(max_length=40, blank=True)
    provider_status = models.CharField(max_length=20, blank=True)
    idempotency_key = models.CharField(max_length=36, blank=True)
    failure_reason = models.CharField(max_length=300, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    approved_by_id = models.UUIDField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "marketplace_payout"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="payout_positive"),
            models.UniqueConstraint(
                fields=["tenant", "provider_payout_id"],
                condition=~Q(provider_payout_id=""),
                name="uniq_payout_provider_id",
            ),
            models.UniqueConstraint(
                fields=["tenant", "idempotency_key"],
                condition=~Q(idempotency_key=""),
                name="uniq_payout_idempotency_key",
            ),
        ]
        indexes = [models.Index(fields=["tenant", "status"])]


class SellerReview(TenantOwnedModel):
    seller_order = models.OneToOneField(
        SellerOrder, on_delete=models.CASCADE, related_name="review"
    )
    seller = models.ForeignKey(Seller, on_delete=models.CASCADE, related_name="reviews")
    customer = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="+")
    rating = models.PositiveSmallIntegerField()
    body = models.CharField(max_length=1000, blank=True)

    class Meta:
        db_table = "marketplace_seller_review"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(rating__gte=1) & Q(rating__lte=5), name="seller_rating_range"
            )
        ]


class ShippingZone(TenantOwnedModel):
    """Logistics: rate by destination. PIN prefixes are matched longest-first, then states."""

    name = models.CharField(max_length=80)
    pin_prefixes = models.JSONField(default=list, blank=True)  # e.g. ["560", "5600"]
    states = models.JSONField(default=list, blank=True)  # Indian state names
    rate = models.DecimalField(max_digits=10, decimal_places=2)
    free_above = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "marketplace_shipping_zone"
        ordering = ["position", "name"]
        constraints = [
            models.CheckConstraint(condition=Q(rate__gte=0), name="zone_rate_non_negative")
        ]
