"""Payment configuration and payment records. No card data is ever stored here: the shopper pays
on Razorpay's hosted checkout and we keep only Razorpay's ids, amounts and statuses."""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from core.models import TenantOwnedModel


class PaymentSettings(TenantOwnedModel):
    razorpay_enabled = models.BooleanField(default=False)
    razorpay_key_id = models.CharField(max_length=64, blank=True)  # public by design
    # Fernet-encrypted (apps.payments.crypto); never returned by any API.
    razorpay_key_secret_enc = models.TextField(blank=True)
    razorpay_webhook_secret_enc = models.TextField(blank=True)
    cod_enabled = models.BooleanField(default=True)
    cod_max_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    # Go-live checklist (Phase 13): what Razorpay has actually sent us.
    last_webhook_at = models.DateTimeField(null=True, blank=True)
    last_webhook_event = models.CharField(max_length=60, blank=True)
    live_payment_at = models.DateTimeField(null=True, blank=True)
    # Settlement reconciliation: last fetch, its error, and when a paid payment counts as late.
    recon_last_run_at = models.DateTimeField(null=True, blank=True)
    recon_last_error = models.CharField(max_length=300, blank=True)
    recon_unsettled_days = models.PositiveSmallIntegerField(default=3)

    class Meta:
        db_table = "payments_settings"
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_payment_settings")]


class Payment(TenantOwnedModel):
    class Method(models.TextChoices):
        RAZORPAY = "razorpay", "Online (Razorpay)"
        COD = "cod", "Cash on delivery"
        CASH = "cash", "Cash (in store)"
        UPI = "upi", "UPI (in store)"
        CARD = "card", "Card (in store)"
        OFFLINE = "offline", "Paid offline"  # recorded by staff (manual orders, Phase 12)
        CREDIT = "credit", "Exchange credit"  # value of returned items (exchanges, Phase 12)
        GIFT_CARD = "gift_card", "Gift card"  # provider_payment_id = the card's last 4 (Phase 14)

    class Status(models.TextChoices):
        CREATED = "created", "Awaiting payment"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        PENDING_COD = "pending_cod", "To collect on delivery"
        COLLECTED = "collected", "Collected"
        REFUNDED = "refunded", "Refunded"
        PARTIALLY_REFUNDED = "partially_refunded", "Partially refunded"
        CANCELLED = "cancelled", "Cancelled"

    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="payments")
    method = models.CharField(max_length=10, choices=Method.choices)
    status = models.CharField(max_length=20, choices=Status.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    refunded_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=3, default="INR")
    provider_order_id = models.CharField(max_length=64, blank=True, db_index=True)
    provider_payment_id = models.CharField(max_length=64, blank=True)
    simulated = models.BooleanField(default=False)  # development / CI simulator only
    paid_at = models.DateTimeField(null=True, blank=True)
    failure_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "payments_payment"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gte=0), name="payment_amount_non_negative"),
            models.CheckConstraint(
                condition=Q(refunded_amount__gte=0) & Q(refunded_amount__lte=models.F("amount")),
                name="refund_within_amount",
            ),
            models.UniqueConstraint(
                fields=["tenant", "provider_payment_id"],
                condition=~Q(provider_payment_id=""),
                name="uniq_provider_payment",
            ),
        ]


class Refund(TenantOwnedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSED = "processed", "Processed"
        FAILED = "failed", "Failed"

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    provider_refund_id = models.CharField(max_length=64, blank=True)
    reason = models.CharField(max_length=255, blank=True)
    manual = models.BooleanField(default=False)  # COD / offline refunds recorded by staff
    # A refund given at the till (Phase 12): cash paid out of this shift's drawer.
    pos_shift = models.ForeignKey(
        "pos.Shift", null=True, blank=True, on_delete=models.PROTECT, related_name="refunds"
    )
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "payments_refund"
        ordering = ["-created_at"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="refund_positive")]


class WebhookEvent(TenantOwnedModel):
    """Processed provider events (idempotency: each event id is handled once)."""

    provider = models.CharField(max_length=20, default="razorpay")
    event_id = models.CharField(max_length=80)
    event_type = models.CharField(max_length=60)

    class Meta:
        db_table = "payments_webhook_event"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "provider", "event_id"], name="uniq_webhook_event"
            )
        ]


class SettlementItem(TenantOwnedModel):
    """One line of Razorpay's settlement recon (``/v1/settlements/recon/combined``): a payment,
    refund, transfer or adjustment and the settlement that paid it out. Amounts are in rupees
    (Razorpay sends paise). Matched to our payment or refund by Razorpay's id."""

    class Type(models.TextChoices):
        PAYMENT = "payment", "Payment"
        REFUND = "refund", "Refund"
        TRANSFER = "transfer", "Transfer"
        ADJUSTMENT = "adjustment", "Adjustment"

    entity_id = models.CharField(max_length=64)
    type = models.CharField(max_length=12)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    credit = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    debit = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    fee = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tax = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=3, default="INR")
    settled = models.BooleanField(default=False)
    settlement_id = models.CharField(max_length=64, blank=True)
    settlement_utr = models.CharField(max_length=64, blank=True)
    settled_at = models.DateTimeField(null=True, blank=True)
    occurred_at = models.DateTimeField(null=True, blank=True)  # Razorpay's created_at
    provider_order_id = models.CharField(max_length=64, blank=True)
    provider_payment_id = models.CharField(max_length=64, blank=True)  # for refunds, transfers
    method = models.CharField(max_length=20, blank=True)
    description = models.CharField(max_length=255, blank=True)
    payment = models.ForeignKey(
        Payment, null=True, blank=True, on_delete=models.SET_NULL, related_name="settlements"
    )
    refund = models.ForeignKey(
        Refund, null=True, blank=True, on_delete=models.SET_NULL, related_name="settlements"
    )

    class Meta:
        db_table = "payments_settlement_item"
        ordering = ["-settled_at", "-occurred_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "entity_id"], name="uniq_settlement_entity")
        ]
        indexes = [
            models.Index(fields=["tenant", "settlement_id"]),
            models.Index(fields=["tenant", "settled_at"]),
        ]
