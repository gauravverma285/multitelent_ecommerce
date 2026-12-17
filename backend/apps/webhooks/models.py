"""Outgoing webhooks: endpoints a store registers, the events it emits and each delivery.

Events are written in the same transaction as the change they describe (an outbox), so an
order that rolls back never announces itself, and one change produces one event.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from core.models import TenantOwnedModel


class WebhookEndpoint(TenantOwnedModel):
    url = models.URLField(max_length=500)
    description = models.CharField(max_length=200, blank=True)
    events = models.JSONField(default=list)
    # Signing secret, Fernet-encrypted (payments key ring); shown once when created or rotated.
    secret_enc = models.TextField()
    is_active = models.BooleanField(default=True)
    consecutive_failures = models.PositiveIntegerField(default=0)
    disabled_reason = models.CharField(max_length=200, blank=True)
    disabled_at = models.DateTimeField(null=True, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "webhooks_endpoint"
        ordering = ["created_at"]


class WebhookEvent(TenantOwnedModel):
    type = models.CharField(max_length=40)
    # Set for "once only" events (order.paid:<order id>); empty for repeatable ones.
    key = models.CharField(max_length=120, blank=True)
    payload = models.JSONField()

    class Meta:
        db_table = "webhooks_event"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "key"], condition=~Q(key=""), name="uniq_webhook_event_key"
            )
        ]


class WebhookDelivery(TenantOwnedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Delivered"
        GAVE_UP = "gave_up", "Gave up"

    endpoint = models.ForeignKey(
        WebhookEndpoint, on_delete=models.CASCADE, related_name="deliveries"
    )
    event = models.ForeignKey(WebhookEvent, on_delete=models.CASCADE, related_name="deliveries")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    response_status = models.PositiveSmallIntegerField(null=True, blank=True)
    response_excerpt = models.CharField(max_length=500, blank=True)
    error = models.CharField(max_length=300, blank=True)
    duration_ms = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "webhooks_delivery"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "next_attempt_at"], name="webhook_delivery_due"),
            models.Index(fields=["endpoint", "-created_at"], name="webhook_delivery_endpoint"),
        ]
