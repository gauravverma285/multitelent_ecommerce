"""AI assistant usage counter (per store per day) for the daily limit. Tenant-owned with RLS."""

from __future__ import annotations

from django.db import models

from core.models import TenantOwnedModel


class AiUsage(TenantOwnedModel):
    day = models.DateField()
    requests = models.PositiveIntegerField(default=0)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "ai_usage"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "day"], name="one_ai_usage_per_day")
        ]
