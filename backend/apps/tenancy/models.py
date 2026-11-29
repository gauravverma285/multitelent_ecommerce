"""Tenant registry.

``Tenant`` and ``TenantDomain`` are platform-level tables: they are read
before a tenant context exists (host resolution), so they are not RLS
protected. Only platform services may write them.
"""

from __future__ import annotations

from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from core.models import TimeStampedModel, UUIDModel

slug_validator = RegexValidator(
    r"^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])$",
    "Use 3-63 lowercase letters, digits or hyphens; must start and end with a letter or digit.",
)
domain_validator = RegexValidator(
    r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$",
    "Enter a valid lowercase domain name.",
)


class Tenant(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        DEACTIVATED = "deactivated", "Deactivated"

    slug = models.CharField(max_length=63, unique=True, validators=[slug_validator])
    name = models.CharField(max_length=200)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    default_currency = models.CharField(max_length=3, default="INR")
    default_locale = models.CharField(max_length=16, default="en")
    timezone = models.CharField(max_length=64, default="Asia/Kolkata")
    activated_at = models.DateTimeField(null=True, blank=True)
    suspended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "tenancy_tenant"
        constraints = [
            models.CheckConstraint(
                condition=Q(slug__regex=r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$"),
                name="tenant_slug_format",
            ),
            models.CheckConstraint(
                condition=Q(default_currency__regex=r"^[A-Z]{3}$"),
                name="tenant_currency_iso4217",
            ),
        ]

    def __str__(self) -> str:
        return self.slug

    @property
    def is_active(self) -> bool:
        return self.status == self.Status.ACTIVE


class TenantDomain(UUIDModel, TimeStampedModel):
    class Kind(models.TextChoices):
        SUBDOMAIN = "subdomain", "Platform subdomain"
        CUSTOM = "custom", "Custom domain"

    class Verification(models.TextChoices):
        PENDING = "pending", "Pending"
        VERIFIED = "verified", "Verified"
        FAILED = "failed", "Failed"

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="domains")
    domain = models.CharField(max_length=253, unique=True, validators=[domain_validator])
    kind = models.CharField(max_length=16, choices=Kind.choices)
    is_primary = models.BooleanField(default=False)
    verification_status = models.CharField(
        max_length=16, choices=Verification.choices, default=Verification.PENDING
    )
    # Value the tenant publishes in DNS (TXT _commerce-verify.<domain>). Public by design.
    verification_token = models.CharField(max_length=64, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "tenancy_tenant_domain"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant"], condition=Q(is_primary=True), name="tenant_one_primary_domain"
            ),
            models.CheckConstraint(condition=Q(domain=Lower("domain")), name="domain_lowercase"),
        ]
        indexes = [models.Index(fields=["tenant", "kind"])]

    def __str__(self) -> str:
        return self.domain

    @property
    def is_verified(self) -> bool:
        return self.verification_status == self.Verification.VERIFIED
