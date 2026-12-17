"""API keys for the store's public API.

The full key (``ck_<prefix>_<secret>``) is shown once; only its SHA-256 hash is stored. A key
acts with its creator's permissions, limited further by its scopes, so it can never do more
than the person who made it is allowed to do now.
"""

from __future__ import annotations

from django.db import models

from core.models import TenantOwnedModel


class ApiKey(TenantOwnedModel):
    name = models.CharField(max_length=80)
    prefix = models.CharField(max_length=16, unique=True)  # "ck_" + 10 characters, shown in lists
    secret_hash = models.CharField(max_length=64)
    scopes = models.JSONField(default=list)
    created_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    last_used_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "public_api_key"
        ordering = ["-created_at"]
