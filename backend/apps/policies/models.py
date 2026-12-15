"""Store policies (Phase 16): terms, privacy, refund and shipping pages per store."""

from __future__ import annotations

from django.db import models

from core.models import TenantOwnedModel


class StorePolicy(TenantOwnedModel):
    class Kind(models.TextChoices):
        TERMS = "terms", "Terms and conditions"
        PRIVACY = "privacy", "Privacy policy"
        REFUND = "refund", "Refund and returns policy"
        SHIPPING = "shipping", "Shipping policy"

    kind = models.CharField(max_length=10, choices=Kind.choices)
    title = models.CharField(max_length=120)
    # A small safe text format (paragraphs, # headings, - lists, [text](https://...) links),
    # rendered without raw HTML by the storefront.
    body = models.TextField()
    published = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)
    updated_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "policies_store_policy"
        ordering = ["kind"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "kind"], name="uniq_policy_kind_per_tenant")
        ]
