"""Accounts with third-party providers (couriers, WhatsApp, payouts), configured per store.

A store, or a marketplace seller for providers that allow it, enters its own keys. They are
Fernet-encrypted at rest and never returned by any API. Drivers live with the feature that uses
them; this app only stores accounts, checks their keys and logs calls.
"""

from __future__ import annotations

import secrets

from django.db import models

from core.models import TenantOwnedModel


def _callback_token() -> str:
    return secrets.token_urlsafe(24)


class IntegrationAccount(TenantOwnedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Not enabled"
        ACTIVE = "active", "Active"
        ERROR = "error", "Needs attention"
        DISABLED = "disabled", "Disabled"

    class Mode(models.TextChoices):
        TEST = "test", "Test (sandbox)"
        LIVE = "live", "Live"

    # Null: the store's own account. Otherwise a marketplace seller's own account.
    seller = models.ForeignKey(
        "marketplace.Seller",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="integration_accounts",
    )
    provider = models.CharField(max_length=40)
    mode = models.CharField(max_length=4, choices=Mode.choices, default=Mode.LIVE)
    label = models.CharField(max_length=80)
    # Encrypted JSON of the provider's credential fields (apps.integrations.services).
    credentials_enc = models.TextField(blank=True)
    # Non-secret options (pickup location, template mapping, ...).
    settings = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_check_ok = models.BooleanField(null=True)
    last_check_message = models.CharField(max_length=300, blank=True)
    # Part of the inbound webhook URL given to the provider.
    callback_token = models.CharField(max_length=48, unique=True, default=_callback_token)
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "integrations_account"
        ordering = ["created_at"]
        indexes = [models.Index(fields=["tenant", "provider"], name="integ_account_provider")]

    def __str__(self) -> str:
        return f"{self.provider}: {self.label}"


class IntegrationCall(TenantOwnedModel):
    """One HTTP call to or from a provider. Paths only (no query string), never bodies."""

    class Direction(models.TextChoices):
        OUT = "out", "To the provider"
        IN = "in", "From the provider"

    account = models.ForeignKey(IntegrationAccount, on_delete=models.CASCADE, related_name="calls")
    direction = models.CharField(max_length=3, choices=Direction.choices, default=Direction.OUT)
    method = models.CharField(max_length=8)
    path = models.CharField(max_length=300)
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    ok = models.BooleanField(default=False)
    duration_ms = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        db_table = "integrations_call"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["account", "-created_at"], name="integ_call_account")]


class CourierSettings(TenantOwnedModel):
    """How the store uses its courier accounts (Phase 13). One row per store."""

    class CheckoutPick(models.TextChoices):
        CHEAPEST = "cheapest", "Cheapest"
        FASTEST = "fastest", "Fastest"

    # The store account used for checkout rates and offered first when booking.
    default_account = models.ForeignKey(
        IntegrationAccount, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Checkout shows a live courier rate instead of the flat fee (falls back to it on failure).
    rates_at_checkout = models.BooleanField(default=False)
    checkout_pick = models.CharField(
        max_length=10, choices=CheckoutPick.choices, default=CheckoutPick.CHEAPEST
    )
    # Added to the courier's charge at checkout (the store's handling margin).
    checkout_margin = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    # Marketplace sellers may book through the store's default account.
    sellers_may_use_store_courier = models.BooleanField(default=False)

    class Meta:
        db_table = "integrations_courier_settings"
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_courier_settings")]
