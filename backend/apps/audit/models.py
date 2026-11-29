"""Append-only audit log (UPDATE/DELETE blocked by a trigger, see migration 0002)."""

from django.db import models

from core.models import TenantOptionalModel


class AuditLog(TenantOptionalModel):
    class ActorType(models.TextChoices):
        USER = "user", "User"
        SYSTEM = "system", "System"
        ANONYMOUS = "anonymous", "Anonymous"

    actor_user_id = models.UUIDField(null=True, blank=True, db_index=True)
    actor_type = models.CharField(max_length=16, choices=ActorType.choices)
    action = models.CharField(max_length=100, db_index=True)
    target_type = models.CharField(max_length=100, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    changes = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, blank=True)
    request_id = models.CharField(max_length=64, blank=True)

    class Meta:
        db_table = "audit_log"
        indexes = [
            models.Index(fields=["tenant", "created_at"]),
            models.Index(fields=["target_type", "target_id"]),
        ]
