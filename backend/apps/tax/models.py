"""Per-store GST settings and the invoice number series (Phase 11)."""

from __future__ import annotations

from decimal import Decimal

from django.db import models

from core.models import TenantOwnedModel


class TaxSettings(TenantOwnedModel):
    """GST registration of the store. Off by default: without it orders carry no tax lines."""

    gst_enabled = models.BooleanField(default=False)
    gstin = models.CharField(max_length=15, blank=True)
    legal_name = models.CharField(max_length=200, blank=True)
    address = models.CharField(max_length=500, blank=True)  # registered address (multi-line)
    state_code = models.CharField(max_length=2, blank=True)  # from the GSTIN
    shipping_gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("18"))
    invoice_prefix = models.CharField(max_length=10, default="INV")

    class Meta:
        db_table = "tax_settings"
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_tax_settings")]


class InvoiceSequence(TenantOwnedModel):
    """Gapless invoice counter per financial year (taken under a row lock)."""

    financial_year = models.CharField(max_length=7)  # e.g. 2026-27
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "tax_invoice_sequence"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "financial_year"], name="uniq_invoice_sequence_year"
            )
        ]
