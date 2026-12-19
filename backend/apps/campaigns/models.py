"""Marketing consent and segments (Phase 14, module ``campaigns``).

``MarketingConsent`` is an append-only ledger: every opt-in and opt-out, per channel and
address. The current choice for an address is its latest entry. It is recorded whether or not
the Campaigns module is on (unsubscribe links, newsletter sign-ups and WhatsApp STOP replies
always count); the module only adds the places that ask for consent and the audience screens.
"""

from __future__ import annotations

from django.db import models

from core.models import TenantOwnedModel


class Channel(models.TextChoices):
    EMAIL = "email", "Email"
    WHATSAPP = "whatsapp", "WhatsApp"


class MarketingConsent(TenantOwnedModel):
    class Source(models.TextChoices):
        CHECKOUT = "checkout", "Checkout"
        ACCOUNT = "account", "Account page"
        NEWSLETTER = "newsletter", "Newsletter form"
        UNSUBSCRIBE = "unsubscribe", "Unsubscribe link"
        REPLY = "reply", "WhatsApp reply (STOP)"
        IMPORT = "import", "Copied from earlier records"

    channel = models.CharField(max_length=10, choices=Channel.choices)
    #: Lower-case email, or E.164 digits without "+" for WhatsApp.
    address = models.CharField(max_length=254)
    customer = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    granted = models.BooleanField()
    source = models.CharField(max_length=12, choices=Source.choices)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)

    class Meta:
        db_table = "marketing_consent"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["tenant", "channel", "address", "-created_at"]),
            models.Index(fields=["tenant", "channel", "customer", "-created_at"]),
        ]


class Segment(TenantOwnedModel):
    """Saved audience rules, combined with AND. Worked out when used, never stored as a list."""

    name = models.CharField(max_length=120)
    rules = models.JSONField(default=list)
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "marketing_segment"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="uniq_segment_name"),
        ]
