"""Inventory: locations, stock ledger, batches, reservations, suppliers, purchasing, transfers.

The ledger (``StockMovement``) is append-only (a DB trigger refuses UPDATE/DELETE).
``StockLevel`` holds the running balance per (variant, location, batch), always changed in the
same transaction as its movement, under a row lock. CHECK constraints make negative stock and
over-reservation impossible regardless of application code.
"""

from __future__ import annotations

from django.db import models
from django.db.models import F, Q

from core.models import TenantOwnedModel


class Location(TenantOwnedModel):
    class Type(models.TextChoices):
        WAREHOUSE = "warehouse", "Warehouse"
        STORE = "store", "Store"
        SELLER = "seller", "Seller location"  # Phase 9

    code = models.SlugField(max_length=40)
    name = models.CharField(max_length=120)
    type = models.CharField(max_length=10, choices=Type.choices, default=Type.WAREHOUSE)
    address_line1 = models.CharField(max_length=200, blank=True)
    address_line2 = models.CharField(max_length=200, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    postal_code = models.CharField(max_length=20, blank=True)
    country = models.CharField(max_length=2, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)
    fulfils_online = models.BooleanField(default=True)
    seller_id = models.UUIDField(null=True, blank=True)  # seller-owned stock (Phase 9)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "inventory_location"
        ordering = ["-is_default", "position", "name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code"], name="uniq_location_code"),
            models.UniqueConstraint(
                fields=["tenant"], condition=Q(is_default=True), name="one_default_location"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class StockSettings(TenantOwnedModel):
    show_quantities = models.BooleanField(default=False)
    low_stock_threshold = models.PositiveIntegerField(default=5)
    reservation_minutes = models.PositiveIntegerField(default=15)

    class Meta:
        db_table = "inventory_settings"
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_stock_settings")]


class InventoryItem(TenantOwnedModel):
    """Per-variant inventory settings and the moving-average unit cost."""

    variant = models.OneToOneField(
        "catalog.ProductVariant", on_delete=models.CASCADE, related_name="inventory"
    )
    track_batches = models.BooleanField(default=False)
    average_cost = models.DecimalField(max_digits=14, decimal_places=4, default=0)

    class Meta:
        db_table = "inventory_item"
        constraints = [
            models.CheckConstraint(condition=Q(average_cost__gte=0), name="avg_cost_non_negative")
        ]


class Batch(TenantOwnedModel):
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="batches"
    )
    number = models.CharField(max_length=60)
    manufactured_on = models.DateField(null=True, blank=True)
    expires_on = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "inventory_batch"
        ordering = [F("expires_on").asc(nulls_last=True), "number"]
        constraints = [
            models.UniqueConstraint(fields=["variant", "number"], name="uniq_batch_number"),
            models.CheckConstraint(
                condition=Q(manufactured_on__isnull=True)
                | Q(expires_on__isnull=True)
                | Q(expires_on__gte=F("manufactured_on")),
                name="batch_expiry_after_manufacture",
            ),
        ]

    def __str__(self) -> str:
        return self.number


class StockLevel(TenantOwnedModel):
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="stock_levels"
    )
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="stock_levels")
    batch = models.ForeignKey(
        Batch, null=True, blank=True, on_delete=models.PROTECT, related_name="stock_levels"
    )
    on_hand = models.IntegerField(default=0)
    reserved = models.IntegerField(default=0)
    damaged = models.IntegerField(default=0)

    class Meta:
        db_table = "inventory_stock_level"
        constraints = [
            models.UniqueConstraint(
                fields=["variant", "location", "batch"],
                name="uniq_stock_level",
                nulls_distinct=False,
            ),
            models.CheckConstraint(condition=Q(on_hand__gte=0), name="on_hand_non_negative"),
            models.CheckConstraint(condition=Q(reserved__gte=0), name="reserved_non_negative"),
            models.CheckConstraint(condition=Q(damaged__gte=0), name="damaged_non_negative"),
            models.CheckConstraint(
                condition=Q(reserved__lte=F("on_hand")), name="reserved_within_on_hand"
            ),
        ]
        indexes = [models.Index(fields=["tenant", "location", "variant"])]

    @property
    def available(self) -> int:
        return self.on_hand - self.reserved


class ReorderRule(TenantOwnedModel):
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.CASCADE, related_name="reorder_rules"
    )
    location = models.ForeignKey(Location, on_delete=models.CASCADE, related_name="reorder_rules")
    reorder_point = models.PositiveIntegerField()
    reorder_quantity = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "inventory_reorder_rule"
        constraints = [
            models.UniqueConstraint(fields=["variant", "location"], name="uniq_reorder_rule")
        ]


class StockMovement(TenantOwnedModel):
    class Kind(models.TextChoices):
        RECEIPT = "receipt", "Goods received"
        ADJUSTMENT = "adjustment", "Adjustment"
        COUNT = "count", "Stock count"
        DAMAGE = "damage", "Marked damaged"
        WRITE_OFF = "write_off", "Damaged written off"
        TRANSFER_OUT = "transfer_out", "Transfer out"
        TRANSFER_IN = "transfer_in", "Transfer in"
        RESERVE = "reserve", "Reserved"
        RELEASE = "release", "Reservation released"
        SALE = "sale", "Sold"
        RETURN = "return", "Returned"

    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="stock_movements"
    )
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="movements")
    batch = models.ForeignKey(
        Batch, null=True, blank=True, on_delete=models.PROTECT, related_name="movements"
    )
    kind = models.CharField(max_length=15, choices=Kind.choices)
    on_hand_change = models.IntegerField(default=0)
    reserved_change = models.IntegerField(default=0)
    damaged_change = models.IntegerField(default=0)
    on_hand_after = models.IntegerField()
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    reason = models.CharField(max_length=30, blank=True)
    note = models.CharField(max_length=300, blank=True)
    reference = models.CharField(max_length=60, blank=True)  # e.g. "PO-0003", "TR-0002"
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "inventory_stock_movement"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["tenant", "variant", "-created_at"]),
            models.Index(fields=["tenant", "location", "-created_at"]),
            models.Index(fields=["tenant", "kind", "-created_at"]),
        ]


class Reservation(TenantOwnedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        COMMITTED = "committed", "Committed"
        RELEASED = "released", "Released"
        EXPIRED = "expired", "Expired"

    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="reservations"
    )
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="reservations")
    batch = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    reference = models.CharField(max_length=60)  # order / cart reference (Phase 8)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    expires_at = models.DateTimeField()
    # Units of a committed (sold) reservation put back into stock by cancellations / returns.
    returned_quantity = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "inventory_reservation"
        indexes = [
            models.Index(fields=["tenant", "reference"]),
            models.Index(fields=["status", "expires_at"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=1), name="reservation_quantity_positive"
            ),
            models.CheckConstraint(
                condition=Q(returned_quantity__lte=F("quantity")),
                name="reservation_not_over_returned",
            ),
        ]


# ---------------------------------------------------------------------------
# Purchasing
# ---------------------------------------------------------------------------
class Supplier(TenantOwnedModel):
    code = models.SlugField(max_length=40)
    name = models.CharField(max_length=150)
    contact_name = models.CharField(max_length=120, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    tax_id = models.CharField(max_length=40, blank=True)
    address = models.TextField(blank=True, max_length=1000)
    lead_time_days = models.PositiveSmallIntegerField(null=True, blank=True)
    payment_terms = models.CharField(max_length=100, blank=True)
    currency = models.CharField(max_length=3, default="INR")
    notes = models.TextField(blank=True, max_length=2000)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "inventory_supplier"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code"], name="uniq_supplier_code"),
            models.CheckConstraint(
                condition=Q(currency__regex=r"^[A-Z]{3}$"), name="supplier_currency_iso"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class SupplierItem(TenantOwnedModel):
    supplier = models.ForeignKey(Supplier, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.CASCADE, related_name="supplier_items"
    )
    supplier_sku = models.CharField(max_length=64, blank=True)
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    min_order_quantity = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "inventory_supplier_item"
        constraints = [
            models.UniqueConstraint(fields=["supplier", "variant"], name="uniq_supplier_item")
        ]


class DocumentCounter(TenantOwnedModel):
    """Per-tenant sequential numbers for documents (PO-0001, GRN-0001, TR-0001)."""

    prefix = models.CharField(max_length=5)
    value = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "inventory_document_counter"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "prefix"], name="uniq_document_counter")
        ]


class PurchaseOrder(TenantOwnedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ORDERED = "ordered", "Ordered"
        PARTIAL = "partially_received", "Partially received"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=20)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchase_orders")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="purchase_orders")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    expected_on = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True, max_length=2000)
    currency = models.CharField(max_length=3, default="INR")
    ordered_at = models.DateTimeField(null=True, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "inventory_purchase_order"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="uniq_purchase_order_number")
        ]


class PurchaseOrderLine(TenantOwnedModel):
    purchase_order = models.ForeignKey(
        PurchaseOrder, on_delete=models.CASCADE, related_name="lines"
    )
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="purchase_lines"
    )
    quantity = models.PositiveIntegerField()
    received_quantity = models.PositiveIntegerField(default=0)
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "inventory_purchase_order_line"
        ordering = ["position"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=1), name="po_line_quantity_positive"),
            models.CheckConstraint(
                condition=Q(received_quantity__lte=F("quantity")), name="po_line_not_over_received"
            ),
            models.CheckConstraint(condition=Q(unit_cost__gte=0), name="po_line_cost_non_negative"),
        ]


class GoodsReceipt(TenantOwnedModel):
    number = models.CharField(max_length=20)
    purchase_order = models.ForeignKey(
        PurchaseOrder, on_delete=models.PROTECT, related_name="receipts"
    )
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="receipts")
    note = models.CharField(max_length=300, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "inventory_goods_receipt"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="uniq_goods_receipt_number")
        ]


class GoodsReceiptLine(TenantOwnedModel):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="lines")
    po_line = models.ForeignKey(
        PurchaseOrderLine, on_delete=models.PROTECT, related_name="receipts"
    )
    quantity = models.PositiveIntegerField()
    batch = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        db_table = "inventory_goods_receipt_line"
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=1), name="grn_line_quantity_positive")
        ]


class Transfer(TenantOwnedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        IN_TRANSIT = "in_transit", "In transit"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=20)
    from_location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="+")
    to_location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    note = models.CharField(max_length=300, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "inventory_transfer"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="uniq_transfer_number"),
            models.CheckConstraint(
                condition=~Q(from_location=F("to_location")), name="transfer_distinct_locations"
            ),
        ]


class TransferLine(TenantOwnedModel):
    transfer = models.ForeignKey(Transfer, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="transfer_lines"
    )
    batch = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    received_quantity = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "inventory_transfer_line"
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=1), name="transfer_quantity_positive"),
            models.CheckConstraint(
                condition=Q(received_quantity__lte=F("quantity")),
                name="transfer_not_over_received",
            ),
        ]


class StockCount(TenantOwnedModel):
    """A completed stock count: what was expected, what was counted (audit trail)."""

    number = models.CharField(max_length=20)
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="counts")
    note = models.CharField(max_length=300, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "inventory_stock_count"
        ordering = ["-created_at"]


class StockCountLine(TenantOwnedModel):
    count = models.ForeignKey(StockCount, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="+"
    )
    batch = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.PROTECT)
    expected = models.IntegerField()
    counted = models.PositiveIntegerField()

    class Meta:
        db_table = "inventory_stock_count_line"


class CountSheet(TenantOwnedModel):
    """A planned stock count (Phase 12): draft → in progress → review → applied (or cancelled).

    ``freeze`` stops adjustments, transfers and receipts of the sheet's items at its location
    while it is open; sales still happen and are taken into account. ``blind`` hides the
    expected quantities from counters until the review.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        IN_PROGRESS = "in_progress", "Counting"
        REVIEW = "review", "In review"
        APPLIED = "applied", "Applied"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=20)
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="count_sheets")
    category = models.ForeignKey(
        "catalog.Category", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    freeze = models.BooleanField(default=False)
    blind = models.BooleanField(default=False)
    note = models.CharField(max_length=300, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    applied_count = models.ForeignKey(
        StockCount, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        db_table = "inventory_count_sheet"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="uniq_count_sheet_number")
        ]


class CountSheetLine(TenantOwnedModel):
    sheet = models.ForeignKey(CountSheet, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey(
        "catalog.ProductVariant", on_delete=models.PROTECT, related_name="+"
    )
    batch = models.ForeignKey(Batch, null=True, blank=True, on_delete=models.PROTECT)
    # On hand when counting started, and when this line was counted: sales in between are the
    # difference, so the variance is counted vs expected at the moment of counting.
    start_on_hand = models.IntegerField(null=True, blank=True)
    expected = models.IntegerField(null=True, blank=True)
    counted = models.IntegerField(null=True, blank=True)
    counted_at = models.DateTimeField(null=True, blank=True)
    recount = models.BooleanField(default=False)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "inventory_count_sheet_line"
        ordering = ["position"]
        constraints = [
            models.CheckConstraint(
                condition=Q(counted__isnull=True) | Q(counted__gte=0),
                name="count_sheet_counted_non_negative",
            )
        ]
