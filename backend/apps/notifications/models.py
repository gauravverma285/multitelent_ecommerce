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
