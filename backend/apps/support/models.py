"""Support tickets raised by tenants and answered by platform staff.

Tickets and messages are tenant-owned (RLS). Platform staff reach them only
through explicit cross-tenant platform services. Internal notes are never
returned to tenant users.
"""

from __future__ import annotations

from django.db import models

from core.models import TenantOwnedModel


class Ticket(TenantOwnedModel):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        PENDING = "pending", "Waiting on store"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        NORMAL = "normal", "Normal"
        HIGH = "high", "High"
        URGENT = "urgent", "Urgent"

    class Category(models.TextChoices):
        GENERAL = "general", "General"
        BILLING = "billing", "Billing"
        TECHNICAL = "technical", "Technical"
        ACCOUNT = "account", "Account"

    subject = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.NORMAL)
    category = models.CharField(max_length=12, choices=Category.choices, default=Category.GENERAL)
    created_by = models.ForeignKey(
        "accounts.User", on_delete=models.PROTECT, related_name="support_tickets"
    )
    assigned_to_id = models.UUIDField(null=True, blank=True)  # platform staff user
    last_message_at = models.DateTimeField()

    class Meta:
        db_table = "support_ticket"
        indexes = [
            models.Index(fields=["tenant", "status"]),
            models.Index(fields=["status", "last_message_at"]),
        ]

    def __str__(self) -> str:
        return self.subject


class TicketMessage(TenantOwnedModel):
    class Side(models.TextChoices):
        TENANT = "tenant", "Store"
        PLATFORM = "platform", "Platform support"

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="messages")
    # Author snapshot: platform authors live outside the tenant, so no FK across RLS.
    author_id = models.UUIDField()
    author_name = models.CharField(max_length=200)
    side = models.CharField(max_length=10, choices=Side.choices)
    body = models.TextField(max_length=10000)
    is_internal = models.BooleanField(default=False)

    class Meta:
        db_table = "support_ticket_message"
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(is_internal=True, side="tenant"),
                name="internal_notes_are_platform_only",
            )
        ]
