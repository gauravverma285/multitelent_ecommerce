"""Per-store outgoing email (SMTP) settings. Without them the store's emails use the platform's
sender. The password is Fernet-encrypted (apps.notifications.mail) and never returned by any API."""

from __future__ import annotations

from django.db import models

from core.models import TenantOwnedModel


class StoreEmailSettings(TenantOwnedModel):
    class Security(models.TextChoices):
        STARTTLS = "starttls", "STARTTLS (usually port 587)"
        SSL = "ssl", "SSL/TLS (usually port 465)"

    enabled = models.BooleanField(default=False)
    host = models.CharField(max_length=253, blank=True)
    port = models.PositiveIntegerField(default=587)
    security = models.CharField(max_length=10, choices=Security.choices, default=Security.STARTTLS)
    username = models.CharField(max_length=254, blank=True)
    password_enc = models.TextField(blank=True)
    from_email = models.EmailField(blank=True)
    from_name = models.CharField(max_length=100, blank=True)
    reply_to = models.EmailField(blank=True)
    last_tested_at = models.DateTimeField(null=True, blank=True)
    last_test_ok = models.BooleanField(null=True)
    last_error = models.CharField(max_length=255, blank=True)
    last_error_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "notifications_store_email_settings"
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_store_email_settings")]


# ---------------------------------------------------------------------------
# Push notifications (Phase 11): Firebase Cloud Messaging for the customer and seller apps.
# ---------------------------------------------------------------------------
class DeviceToken(TenantOwnedModel):
    """An app install that can receive pushes. A token belongs to whoever signed in last on it."""

    class App(models.TextChoices):
        CUSTOMER = "customer", "Customer app"
        SELLER = "seller", "Seller app"

    class Platform(models.TextChoices):
        ANDROID = "android", "Android"
        IOS = "ios", "iOS"

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="devices")
    app = models.CharField(max_length=10, choices=App.choices)
    platform = models.CharField(max_length=10, choices=Platform.choices)
    token = models.CharField(max_length=512)
    last_seen_at = models.DateTimeField()

    class Meta:
        db_table = "notifications_device_token"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "app", "token"], name="device_token_unique")
        ]
        indexes = [models.Index(fields=["tenant", "user", "app"])]


class NotificationPreference(TenantOwnedModel):
    """Which pushes (and, for sellers, emails) a person wants. Missing row = everything on."""

    user = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="notification_preferences"
    )
    order_updates = models.BooleanField(default=True)
    delivery = models.BooleanField(default=True)
    returns = models.BooleanField(default=True)
    seller_orders = models.BooleanField(default=True)
    payouts = models.BooleanField(default=True)
    products = models.BooleanField(default=True)
    # Seller emails (account status emails always go out).
    email_seller_orders = models.BooleanField(default=True)
    email_payouts = models.BooleanField(default=True)
    email_products = models.BooleanField(default=True)

    class Meta:
        db_table = "notifications_preference"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "user"], name="one_notification_preference")
        ]


class PushLog(TenantOwnedModel):
    """One row per event and person already pushed: makes sending idempotent (task retries,
    duplicate triggers)."""

    key = models.CharField(max_length=120)
    user_id_ref = models.UUIDField()
    sent = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "notifications_push_log"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "key", "user_id_ref"], name="push_once")
        ]
