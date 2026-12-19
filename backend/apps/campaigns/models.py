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
        #: Meta said the person stopped this business's marketing messages in WhatsApp.
        WHATSAPP = "whatsapp", "WhatsApp setting"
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


# --- email campaigns (Phase 14 step 7) -------------------------------------------------------


class CampaignSettings(TenantOwnedModel):
    #: Campaign emails sent per hour, across all campaigns (the store's mail server limits).
    hourly_limit = models.PositiveIntegerField(default=500)
    #: WhatsApp campaign messages per hour (Meta's tiers limit people reached per day).
    whatsapp_hourly_limit = models.PositiveIntegerField(default=250)

    class Meta:
        db_table = "marketing_campaign_settings"
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_campaign_settings")]


class Campaign(TenantOwnedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SCHEDULED = "scheduled", "Scheduled"
        SENDING = "sending", "Sending"
        PAUSED = "paused", "Paused"
        SENT = "sent", "Sent"
        CANCELLED = "cancelled", "Cancelled"

    name = models.CharField(max_length=120)
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.EMAIL)
    subject = models.CharField(max_length=150, blank=True)
    preheader = models.CharField(max_length=150, blank=True)
    #: None = every customer who agreed to email offers.
    segment = models.ForeignKey(
        Segment, null=True, blank=True, on_delete=models.PROTECT, related_name="campaigns"
    )
    blocks = models.JSONField(default=list)
    #: WhatsApp: an approved MARKETING template, its language, and what fills each {{n}}.
    template = models.CharField(max_length=512, blank=True)
    language = models.CharField(max_length=15, blank=True)
    params = models.JSONField(default=list, blank=True)
    coupon_code = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    send_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    #: Consecutive runs whose batch failed (the server refused or was down). 5 pauses it.
    failures = models.PositiveSmallIntegerField(default=0)
    last_error = models.CharField(max_length=255, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)
    scheduled_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "marketing_campaign"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "status", "send_at"])]


class CampaignRecipient(TenantOwnedModel):
    class Status(models.TextChoices):
        QUEUED = "queued", "Waiting"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Not sent (unsubscribed or cancelled)"

    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="recipients")
    customer = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    email = models.EmailField(max_length=254, blank=True)
    #: WhatsApp: E.164 digits without "+".
    phone = models.CharField(max_length=16, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.QUEUED)
    error = models.CharField(max_length=255, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    opened_at = models.DateTimeField(null=True, blank=True)
    clicked_at = models.DateTimeField(null=True, blank=True)  # first click
    last_clicked_at = models.DateTimeField(null=True, blank=True)
    unsubscribed_at = models.DateTimeField(null=True, blank=True)
    #: WhatsApp: the message (its delivery and read receipts come through the webhook), tries
    #: so far, and when a rate-limited send may be tried again.
    message = models.OneToOneField(
        "whatsapp.WhatsAppMessage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="campaign_recipient",
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    next_try_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "marketing_campaign_recipient"
        constraints = [
            # One message per person per campaign.
            models.UniqueConstraint(
                fields=["campaign", "email"],
                name="one_email_per_campaign",
                condition=~models.Q(email=""),
            ),
            models.UniqueConstraint(
                fields=["campaign", "phone"],
                name="one_whatsapp_per_campaign",
                condition=~models.Q(phone=""),
            ),
        ]
        indexes = [
            models.Index(fields=["campaign", "status"]),
            models.Index(fields=["tenant", "sent_at"]),
            models.Index(fields=["tenant", "customer", "last_clicked_at"]),
        ]


class CampaignOrder(TenantOwnedModel):
    """An order placed within 7 days of a click on a campaign email (the latest click wins)."""

    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="orders")
    recipient = models.ForeignKey(
        CampaignRecipient, on_delete=models.CASCADE, related_name="orders"
    )
    order = models.OneToOneField(
        "orders.Order", on_delete=models.CASCADE, related_name="campaign_credit"
    )

    class Meta:
        db_table = "marketing_campaign_order"
