"""WhatsApp order updates (Phase 13, module ``whatsapp``).

The store connects its own WhatsApp Business account (Cloud API) in Integrations, maps each order
event to a template Meta approved, and customers who opted in get those templates on WhatsApp.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from core.models import TenantOwnedModel


class WhatsAppSettings(TenantOwnedModel):
    """Which account sends, and the template for each event (``events``)::

    {"order_confirmed": {"enabled": true, "template": "order_confirmed", "language": "en",
                         "params": ["customer_name", "order_number", "amount"]}, ...}
    """

    account = models.ForeignKey(
        "integrations.IntegrationAccount",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    events = models.JSONField(default=dict, blank=True)
    offer_at_checkout = models.BooleanField(default=True)

    class Meta:
        db_table = "whatsapp_settings"
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_whatsapp_settings")]


class WhatsAppConsent(TenantOwnedModel):
    """A phone number's choice about order updates on WhatsApp. Kept per number (guests have no
    account) and linked to the customer when there is one. Off until the customer ticks it."""

    class Source(models.TextChoices):
        CHECKOUT = "checkout", "Checkout"
        ACCOUNT = "account", "Account page"
        REPLY = "reply", "WhatsApp reply"

    #: E.164 digits without "+", as WhatsApp's wa_id (e.g. 919876543210).
    phone = models.CharField(max_length=16)
    customer = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    opted_in = models.BooleanField(default=False)
    source = models.CharField(max_length=10, choices=Source.choices)
    opted_in_at = models.DateTimeField(null=True, blank=True)
    opted_out_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "whatsapp_consent"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "phone"], name="uniq_whatsapp_consent_phone")
        ]
        indexes = [models.Index(fields=["tenant", "customer"], name="wa_consent_customer")]


class WhatsAppMessage(TenantOwnedModel):
    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        ACCEPTED = "accepted", "Accepted by WhatsApp"
        SENT = "sent", "Sent"
        DELIVERED = "delivered", "Delivered"
        READ = "read", "Read"
        FAILED = "failed", "Failed"

    account = models.ForeignKey(
        "integrations.IntegrationAccount",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    order = models.ForeignKey(
        "orders.Order",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="whatsapp_messages",
    )
    customer = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    phone = models.CharField(max_length=16)
    event = models.CharField(max_length=30)
    template = models.CharField(max_length=512)
    language = models.CharField(max_length=15)
    params = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    error = models.CharField(max_length=300, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    provider_message_id = models.CharField(max_length=200, blank=True)
    #: One message per order event (e.g. ``order_confirmed:<order>``, ``shipped:<shipment>``).
    key = models.CharField(max_length=120)
    sent_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "whatsapp_message"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "key"], name="uniq_whatsapp_message_key"),
        ]
        indexes = [
            models.Index(
                fields=["tenant", "provider_message_id"],
                name="wa_msg_provider_id",
                condition=~Q(provider_message_id=""),
            ),
        ]
