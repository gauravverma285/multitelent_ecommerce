"""Point of sale shifts (Phase 12): a till session with a starting float, cash in/out entries
and a cash count at closing."""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from core.models import TenantOwnedModel


class PosSettings(TenantOwnedModel):
    # Sales need an open shift. Created on first use: on for new POS set-ups, off for stores
    # that already sold through POS before shifts existed (nothing changes for them).
    require_shift = models.BooleanField(default=True)

    class Meta:
        db_table = "pos_settings"
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_pos_settings")]


class Shift(TenantOwnedModel):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"

    number = models.CharField(max_length=20)
    location = models.ForeignKey(
        "inventory.Location", on_delete=models.PROTECT, related_name="pos_shifts"
    )
    register = models.CharField(max_length=40, default="Till 1")
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.OPEN)
    opening_float = models.DecimalField(max_digits=12, decimal_places=2)
    opened_by_id = models.UUIDField()
    opened_at = models.DateTimeField()
    closed_by_id = models.UUIDField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    # Kept at closing: what the drawer should hold, and what was counted.
    expected_cash = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    counted_cash = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        db_table = "pos_shift"
        ordering = ["-opened_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="uniq_pos_shift_number"),
            models.UniqueConstraint(
                fields=["tenant", "location", "register"],
                condition=Q(status="open"),
                name="one_open_shift_per_register",
            ),
            models.CheckConstraint(condition=Q(opening_float__gte=0), name="shift_float_positive"),
        ]


class CashMovement(TenantOwnedModel):
    class Kind(models.TextChoices):
        IN = "in", "Cash in"
        OUT = "out", "Cash out"

    class Reason(models.TextChoices):
        BANK_DEPOSIT = "bank_deposit", "Bank deposit"
        PETTY_CASH = "petty_cash", "Petty cash"
        FLOAT_TOP_UP = "float_top_up", "Float top-up"
        OTHER = "other", "Other"

    shift = models.ForeignKey(Shift, on_delete=models.CASCADE, related_name="cash_movements")
    kind = models.CharField(max_length=3, choices=Kind.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.CharField(max_length=20, choices=Reason.choices)
    note = models.CharField(max_length=200, blank=True)
    created_by_id = models.UUIDField()

    class Meta:
        db_table = "pos_cash_movement"
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="cash_movement_positive")
        ]
