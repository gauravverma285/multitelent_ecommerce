"""Gift cards (Phase 14, module ``gift_cards``).

A gift card's value lives in an append-only ledger (``GiftCardEntry``). ``GiftCard.balance`` is the
sum of the entries and is only changed under the card's row lock, by ``apps.gift_cards.services``;
the database refuses a negative balance.

Codes are secrets. A card is found by ``code_hash``, a keyed HMAC of the code; only the last 4
characters are kept in clear. ``code_enc`` is the code encrypted with the payment key ring, kept
only so the card's email can be sent later (a scheduled send) or sent again.
"""

from __future__ import annotations

from decimal import Decimal

from django.db import models
from django.db.models import Q

from core.models import TenantOwnedModel


def default_presets() -> list[int]:
    return [500, 1000, 2000]


class GiftCardSettings(TenantOwnedModel):
    #: How long a new card lasts, in months.
    validity_months = models.PositiveSmallIntegerField(default=12)
    #: Customers can buy cards on the storefront (paid online).
    sell_online = models.BooleanField(default=False)
    #: Amounts offered on the storefront, in rupees.
    preset_amounts = models.JSONField(default=default_presets)
    allow_custom = models.BooleanField(default=True)
    custom_min = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("100"))
    custom_max = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("10000"))

    class Meta:
        db_table = "gift_card_settings"
        constraints = [
            models.UniqueConstraint(fields=["tenant"], name="one_gift_card_settings"),
            models.CheckConstraint(
                condition=Q(validity_months__gte=1), name="gift_card_validity_positive"
            ),
            models.CheckConstraint(
                condition=Q(custom_min__gt=0) & Q(custom_max__gte=models.F("custom_min")),
                name="gift_card_custom_range",
            ),
        ]


class GiftCard(TenantOwnedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        DISABLED = "disabled", "Disabled"
        EXPIRED = "expired", "Expired"

    code_hash = models.CharField(max_length=64)
    last4 = models.CharField(max_length=4)
    code_enc = models.TextField(blank=True)
    initial_value = models.DecimalField(max_digits=12, decimal_places=2)
    balance = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default="INR")
    expires_on = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    recipient_name = models.CharField(max_length=120, blank=True)
    recipient_email = models.EmailField(blank=True)
    sender_name = models.CharField(max_length=120, blank=True)
    #: Told when the card has been emailed (a card bought on the storefront).
    sender_email = models.EmailField(blank=True)
    message = models.CharField(max_length=500, blank=True)
    #: Email the card at this time (None = at once).
    send_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    issued_by_id = models.UUIDField(null=True, blank=True)
    #: The order that bought the card (selling gift cards, step 4).
    order = models.ForeignKey(
        "orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = "gift_card"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code_hash"], name="uniq_gift_card_code"),
            models.CheckConstraint(
                condition=Q(balance__gte=Decimal("0")), name="gift_card_balance_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(initial_value__gt=Decimal("0")), name="gift_card_value_positive"
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "status", "expires_on"]),
            models.Index(fields=["tenant", "send_at"]),
            models.Index(fields=["tenant", "last4"]),
        ]


class GiftCardEntry(TenantOwnedModel):
    class Kind(models.TextChoices):
        ISSUE = "issue", "Issued"
        REDEEM = "redeem", "Spent on an order"
        REFUND = "refund", "Refunded to the card"
        ADJUST = "adjust", "Adjusted by the store"
        EXPIRE = "expire", "Expired"

    card = models.ForeignKey(GiftCard, on_delete=models.CASCADE, related_name="entries")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)  # signed
    balance_after = models.DecimalField(max_digits=12, decimal_places=2)
    order = models.ForeignKey(
        "orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    #: The order payment a redeem entry made (refunds of that payment come back to this card).
    payment = models.ForeignKey(
        "payments.Payment", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    note = models.CharField(max_length=200, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "gift_card_entry"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["card", "-created_at"])]


class CartGiftCard(TenantOwnedModel):
    """A card the shopper entered at checkout. Only the card is remembered, never the code."""

    cart = models.ForeignKey("orders.Cart", on_delete=models.CASCADE, related_name="gift_cards")
    card = models.ForeignKey(GiftCard, on_delete=models.CASCADE, related_name="+")

    class Meta:
        db_table = "gift_card_cart"
        constraints = [
            models.UniqueConstraint(fields=["cart", "card"], name="uniq_gift_card_per_cart")
        ]


class GiftCardPurchase(TenantOwnedModel):
    """What a customer asked for when buying a card. The card is issued once the order is
    paid (``card`` is then set)."""

    order = models.OneToOneField(
        "orders.Order", on_delete=models.CASCADE, related_name="gift_card_purchase"
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    recipient_name = models.CharField(max_length=120)
    recipient_email = models.EmailField()
    sender_name = models.CharField(max_length=120, blank=True)
    message = models.CharField(max_length=500, blank=True)
    send_at = models.DateTimeField(null=True, blank=True)
    card = models.ForeignKey(
        GiftCard, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        db_table = "gift_card_purchase"
