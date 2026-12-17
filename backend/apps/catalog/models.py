"""Catalog: categories (unlimited depth), dynamic attributes, products, variants, bundles.

Every model is tenant-owned with FORCEd RLS (migration 0002). Many-to-many links use explicit
tenant-owned "through" models so no table escapes RLS, and DB triggers reject references to
rows of another tenant (Django cannot express composite foreign keys).
"""

from __future__ import annotations

from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.core.files.storage import storages
from django.db import models
from django.db.models import Q
from django.db.models.functions import Upper

from core.models import TenantOwnedModel
from core.storage import tenant_upload_path


def _public_storage():  # type: ignore[no-untyped-def]
    return storages["media"]


def _private_storage():  # type: ignore[no-untyped-def]
    return storages["default"]


def _document_path(instance: models.Model, filename: str) -> str:
    return tenant_upload_path("catalog-documents", filename, tenant_id=instance.tenant_id)  # type: ignore[attr-defined]


def _file_path(instance: models.Model, filename: str) -> str:
    return tenant_upload_path("product-files", filename, tenant_id=instance.tenant_id)  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------
class Category(TenantOwnedModel):
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120)
    description = models.TextField(blank=True, max_length=5000)
    image = models.ForeignKey(
        "builder.MediaAsset", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    seo_title = models.CharField(max_length=70, blank=True)
    seo_description = models.CharField(max_length=160, blank=True)
    is_active = models.BooleanField(default=True)
    position = models.PositiveIntegerField(default=0)
    # GST (Phase 11): defaults for the products in this category and its children.
    hsn_code = models.CharField(max_length=8, blank=True)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    # Materialised path of ancestor ids ("<root>/<child>/<self>/"): descendants are a prefix match.
    path = models.TextField(db_index=True)
    depth = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "catalog_category"
        ordering = ["path"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "slug"], name="uniq_category_slug"),
            models.CheckConstraint(
                condition=~Q(parent=models.F("id")), name="category_not_own_parent"
            ),
        ]
        indexes = [models.Index(fields=["tenant", "parent", "position"])]

    def __str__(self) -> str:
        return self.name


# ---------------------------------------------------------------------------
# Attributes
# ---------------------------------------------------------------------------
class Attribute(TenantOwnedModel):
    class Type(models.TextChoices):
        TEXT = "text", "Text"
        NUMBER = "number", "Number"
        DROPDOWN = "dropdown", "Dropdown"
        MULTI_SELECT = "multi_select", "Multi-select"
        BOOLEAN = "boolean", "Yes / no"
        DATE = "date", "Date"
        IMAGE = "image", "Image"
        FILE = "file", "File (PDF)"
        COLOR = "color", "Color"
        MEASUREMENT = "measurement", "Measurement"
        RANGE = "range", "Range"

    code = models.SlugField(max_length=60)
    name = models.CharField(max_length=100)
    type = models.CharField(max_length=20, choices=Type.choices)
    is_required = models.BooleanField(default=False)
    is_searchable = models.BooleanField(default=False)
    is_filterable = models.BooleanField(default=False)
    is_variant = models.BooleanField(default=False)
    is_specification = models.BooleanField(default=True)
    is_global = models.BooleanField(default=False, help_text="Applies to every product.")
    default_value = models.JSONField(null=True, blank=True)
    units = models.JSONField(default=list, blank=True)  # measurement: allowed units
    help_text = models.CharField(max_length=200, blank=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_attribute"
        ordering = ["position", "name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code"], name="uniq_attribute_code"),
            models.CheckConstraint(
                condition=~Q(is_variant=True) | Q(type="dropdown"),
                name="variant_attribute_is_dropdown",
            ),
            models.CheckConstraint(
                condition=~Q(is_filterable=True)
                | Q(type__in=["dropdown", "multi_select", "boolean", "number"]),
                name="filterable_attribute_type",
            ),
            models.CheckConstraint(
                condition=~Q(is_searchable=True) | Q(type__in=["text", "dropdown", "multi_select"]),
                name="searchable_attribute_type",
            ),
        ]

    def __str__(self) -> str:
        return self.code


class AttributeOption(TenantOwnedModel):
    attribute = models.ForeignKey(Attribute, on_delete=models.CASCADE, related_name="options")
    value = models.SlugField(max_length=60)
    label = models.CharField(max_length=100)
    swatch = models.CharField(max_length=7, blank=True)  # optional hex color
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_attribute_option"
        ordering = ["position", "label"]
        constraints = [
            models.UniqueConstraint(fields=["attribute", "value"], name="uniq_attribute_option"),
            models.CheckConstraint(
                condition=Q(swatch="") | Q(swatch__regex=r"^#[0-9a-f]{6}$"),
                name="option_swatch_hex",
            ),
        ]


class CategoryAttribute(TenantOwnedModel):
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="attribute_links")
    attribute = models.ForeignKey(
        Attribute, on_delete=models.CASCADE, related_name="category_links"
    )
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_category_attribute"
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(
                fields=["category", "attribute"], name="uniq_category_attribute"
            )
        ]


class Document(TenantOwnedModel):
    """Public PDF referenced by "file" attributes (datasheets, manuals)."""

    file = models.FileField(upload_to=_document_path, storage=_public_storage, max_length=300)
    name = models.CharField(max_length=255)
    size = models.PositiveIntegerField()
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "catalog_document"
        ordering = ["-created_at"]


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------
class Product(TenantOwnedModel):
    class Type(models.TextChoices):
        SIMPLE = "simple", "Simple"
        VARIABLE = "variable", "Variable"
        BUNDLE = "bundle", "Bundle"

    class Fulfilment(models.TextChoices):
        PHYSICAL = "physical", "Physical"
        DIGITAL = "digital", "Digital"
        SERVICE = "service", "Service"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ACTIVE = "active", "Active"
        ARCHIVED = "archived", "Archived"

    class Interval(models.TextChoices):
        DAY = "day", "Day"
        WEEK = "week", "Week"
        MONTH = "month", "Month"
        YEAR = "year", "Year"

    type = models.CharField(max_length=10, choices=Type.choices, default=Type.SIMPLE)
    fulfilment = models.CharField(
        max_length=10, choices=Fulfilment.choices, default=Fulfilment.PHYSICAL
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200)
    brand = models.CharField(max_length=100, blank=True)
    description = models.TextField(blank=True, max_length=10000)
    primary_category = models.ForeignKey(
        Category, null=True, blank=True, on_delete=models.PROTECT, related_name="primary_products"
    )
    attributes = models.JSONField(default=dict, blank=True)
    variant_attributes = models.JSONField(default=list, blank=True)  # ordered attribute codes

    is_downloadable = models.BooleanField(default=False)
    is_subscription = models.BooleanField(default=False)
    subscription_interval = models.CharField(max_length=5, choices=Interval.choices, blank=True)
    subscription_interval_count = models.PositiveSmallIntegerField(null=True, blank=True)
    subscription_cycles = models.PositiveSmallIntegerField(null=True, blank=True)
    is_customizable = models.BooleanField(default=False)
    is_made_to_order = models.BooleanField(default=False)
    lead_time_days = models.PositiveSmallIntegerField(null=True, blank=True)
    # Partial payments (Phase 12): share of the price paid upfront when bought online; the
    # balance is paid later. 0 = pay in full (the default).
    deposit_percent = models.PositiveSmallIntegerField(default=0)

    seo_title = models.CharField(max_length=70, blank=True)
    seo_description = models.CharField(max_length=160, blank=True)
    # GST (Phase 11): blank / null means "use the primary category's value".
    hsn_code = models.CharField(max_length=8, blank=True)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    # Denormalised from active variants for listing, sorting and price filters.
    price_min = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    price_max = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    search_vector = SearchVectorField(null=True, editable=False)
    published_at = models.DateTimeField(null=True, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True, db_index=True)
    # Marketplace (Phase 9): seller-owned products need approval before they are shown.
    seller = models.ForeignKey(
        "marketplace.Seller",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="products",
    )
    approval_status = models.CharField(
        max_length=10,
        choices=[
            ("approved", "Approved"),
            ("pending", "Waiting for approval"),
            ("rejected", "Rejected"),
        ],
        default="approved",
    )
    rejection_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        db_table = "catalog_product"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "slug"], name="uniq_product_slug"),
            models.CheckConstraint(
                condition=~Q(is_downloadable=True) | Q(fulfilment="digital"),
                name="downloadable_is_digital",
            ),
            models.CheckConstraint(
                condition=~Q(is_subscription=True)
                | (~Q(subscription_interval="") & Q(subscription_interval_count__gte=1)),
                name="subscription_has_interval",
            ),
            models.CheckConstraint(
                condition=~Q(is_made_to_order=True) | Q(lead_time_days__gte=1),
                name="made_to_order_has_lead_time",
            ),
        ]
        indexes = [
            GinIndex(fields=["search_vector"], name="catalog_product_search"),
            GinIndex(fields=["attributes"], name="catalog_product_attrs"),
            models.Index(fields=["tenant", "status", "-published_at"]),
            models.Index(fields=["tenant", "price_min"]),
        ]

    def __str__(self) -> str:
        return self.name


class ProductCategory(TenantOwnedModel):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="category_links")
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="product_links")

    class Meta:
        db_table = "catalog_product_category"
        constraints = [
            models.UniqueConstraint(fields=["product", "category"], name="uniq_product_category")
        ]


class ProductVariant(TenantOwnedModel):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    sku = models.CharField(max_length=64)
    barcode = models.CharField(max_length=64, blank=True)
    price = models.DecimalField(max_digits=12, decimal_places=2)
    compare_at_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    weight_grams = models.PositiveIntegerField(null=True, blank=True)
    # Packed size, for courier rates and bookings (Phase 13). Whole centimetres.
    length_cm = models.PositiveSmallIntegerField(null=True, blank=True)
    width_cm = models.PositiveSmallIntegerField(null=True, blank=True)
    height_cm = models.PositiveSmallIntegerField(null=True, blank=True)
    options = models.JSONField(default=dict, blank=True)  # {variant attribute code: option value}
    position = models.PositiveIntegerField(default=0)
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    track_inventory = models.BooleanField(default=True)  # quantities arrive in Phase 6

    class Meta:
        db_table = "catalog_product_variant"
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(Upper("sku"), "tenant", name="uniq_variant_sku"),
            models.UniqueConstraint(
                fields=["tenant", "barcode"], condition=~Q(barcode=""), name="uniq_variant_barcode"
            ),
            models.UniqueConstraint(
                fields=["product"], condition=Q(is_default=True), name="one_default_variant"
            ),
            models.CheckConstraint(condition=Q(price__gte=0), name="variant_price_non_negative"),
            models.CheckConstraint(
                condition=Q(compare_at_price__isnull=True)
                | Q(compare_at_price__gt=models.F("price")),
                name="compare_at_above_price",
            ),
            models.CheckConstraint(
                condition=Q(cost__isnull=True) | Q(cost__gte=0), name="variant_cost_non_negative"
            ),
        ]


class ProductMedia(TenantOwnedModel):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="media")
    variant = models.ForeignKey(
        ProductVariant, null=True, blank=True, on_delete=models.CASCADE, related_name="media"
    )
    asset = models.ForeignKey("builder.MediaAsset", on_delete=models.PROTECT, related_name="+")
    alt = models.CharField(max_length=200, blank=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_product_media"
        ordering = ["position"]


class BundleItem(TenantOwnedModel):
    bundle = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="bundle_items")
    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT, related_name="in_bundles")
    quantity = models.PositiveSmallIntegerField(default=1)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_bundle_item"
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["bundle", "variant"], name="uniq_bundle_variant"),
            models.CheckConstraint(
                condition=Q(quantity__gte=1) & Q(quantity__lte=99), name="bundle_quantity_range"
            ),
        ]


class CustomizationField(TenantOwnedModel):
    class Kind(models.TextChoices):
        TEXT = "text", "Single line"
        TEXTAREA = "textarea", "Multiple lines"

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="customization_fields"
    )
    label = models.CharField(max_length=100)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.TEXT)
    is_required = models.BooleanField(default=False)
    max_length = models.PositiveSmallIntegerField(default=100)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "catalog_customization_field"
        ordering = ["position"]
        constraints = [
            models.CheckConstraint(
                condition=Q(max_length__gte=1) & Q(max_length__lte=500),
                name="customization_length_range",
            )
        ]


class ProductFile(TenantOwnedModel):
    """Deliverable of a downloadable product. Private storage; never a public URL."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="files")
    file = models.FileField(upload_to=_file_path, storage=_private_storage, max_length=300)
    name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size = models.PositiveBigIntegerField()
    created_by_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "catalog_product_file"
        ordering = ["created_at"]


# ---------------------------------------------------------------------------
# CSV import (Phase 11)
# ---------------------------------------------------------------------------
class ImportJob(TenantOwnedModel):
    """A product CSV upload: checked first (dry run), then applied in the background."""

    class Status(models.TextChoices):
        CHECKING = "checking", "Checking"
        READY = "ready", "Ready to apply"
        APPLYING = "applying", "Applying"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.CHECKING)
    filename = models.CharField(max_length=255)
    content = models.TextField()  # the uploaded CSV (at most 5 MB, UTF-8)
    row_count = models.PositiveIntegerField(default=0)
    # {"create": n, "update": n, "unchanged": n, "error": n} (products)
    summary = models.JSONField(default=dict, blank=True)
    # One entry per product: {"handle", "rows": [..], "action", "name", "errors": [{row, column,
    # message}]}. Recomputed by the apply step with what actually happened.
    results = models.JSONField(default=list, blank=True)
    problem = models.CharField(max_length=500, blank=True)  # a file-level error
    created_by_id = models.UUIDField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "catalog_import_job"
        ordering = ["-created_at"]
