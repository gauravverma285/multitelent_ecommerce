"""Platform-wide settings and announcements (platform tables, not tenant-owned)."""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from core.models import TimeStampedModel, UUIDModel


class PlatformSetting(UUIDModel, TimeStampedModel):
    """Value for a key declared in ``apps.platform_ops.settings_registry``."""

    key = models.CharField(max_length=100, unique=True)
    value = models.JSONField()
    updated_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "platform_setting"

    def __str__(self) -> str:
        return self.key


class Announcement(UUIDModel, TimeStampedModel):
    class Severity(models.TextChoices):
        INFO = "info", "Information"
        WARNING = "warning", "Warning"
        CRITICAL = "critical", "Critical"

    class Audience(models.TextChoices):
        ALL = "all", "All tenants"
        PLANS = "plans", "Tenants on selected plans"

    title = models.CharField(max_length=150)
    # Plain text only; rendered as text by every client (no HTML).
    body = models.TextField(max_length=5000)
    severity = models.CharField(max_length=10, choices=Severity.choices, default=Severity.INFO)
    audience = models.CharField(max_length=10, choices=Audience.choices, default=Audience.ALL)
    plans = models.ManyToManyField("subscriptions.Plan", blank=True, related_name="announcements")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    is_published = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "platform_announcement"
        ordering = ["-starts_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__isnull=True) | Q(ends_at__gt=models.F("starts_at")),
                name="announcement_window_valid",
            )
        ]
        indexes = [models.Index(fields=["is_published", "starts_at"])]

    def __str__(self) -> str:
        return self.title
