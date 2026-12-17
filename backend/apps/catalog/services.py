"""Catalog business rules. Views stay thin; every write goes through here."""

from __future__ import annotations

import itertools
import re
import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import IntegrityError, connection, transaction
from django.db.models import Max, Min, ProtectedError, Q
from django.utils import timezone
from django.utils.text import slugify

from apps.accounts.models import User
from apps.audit import services as audit
from apps.builder.models import MediaAsset
from apps.catalog.attributes import (
    AttributeSpec,
    AttributeValueError,
    clean_text,
    clean_value,
    clean_values,
    display_value,
)
from apps.catalog.models import (
    Attribute,
    AttributeOption,
    BundleItem,
    Category,
    CategoryAttribute,
    CustomizationField,
    Document,
    Product,
    ProductCategory,
    ProductFile,
    ProductMedia,
    ProductVariant,
)
from apps.rbac.selectors import has_permission
from apps.subscriptions.services import current_subscription
from apps.tenancy.models import Tenant

MAX_VARIANTS = 100
MAX_VARIANT_ATTRIBUTES = 3
MAX_MEDIA = 20
MAX_BUNDLE_ITEMS = 20
MAX_CUSTOMIZATION_FIELDS = 10
MAX_OPTIONS = 200
MAX_CATEGORY_DEPTH = 20  # far beyond any real catalog; stops pathological trees
MAX_PRICE = Decimal("9999999999.99")
SKU = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,63}$")
BARCODE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
HEX = re.compile(r"^#[0-9a-f]{6}$")


class CatalogError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def _invalid(fields: dict[str, str], detail: str = "Please fix the highlighted fields.") -> None:
    if fields:
        raise CatalogError("invalid", detail, 400, fields)


def _text(
    value: Any,
    field: str,
    errors: dict[str, str],
    *,
    max_length: int,
    required: bool = False,
    multiline: bool = False,
) -> str:
    try:
        out = clean_text(
            value if value is not None else "", max_length=max_length, multiline=multiline
        )
    except AttributeValueError as exc:
        errors[field] = exc.message
        return ""
    if required and not out:
        errors[field] = "Required."
    return out


def _slug(value: str, field: str, errors: dict[str, str]) -> str:
    s = slugify(value or "")[:120].strip("-")
    if not s:
        errors[field] = "Use letters or numbers."
    return s


def _money(value: Any, field: str, errors: dict[str, str], *, required: bool) -> Decimal | None:
    if value in (None, ""):
        if required:
            errors[field] = "Required."
        return None
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        errors[field] = "Must be an amount."
        return None
    if not d.is_finite() or d < 0 or d > MAX_PRICE or d != d.quantize(Decimal("0.01")):
        errors[field] = "Use a positive amount with at most 2 decimals."
        return None
    return d.quantize(Decimal("0.01"))


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------
def _ancestor_ids(path: str) -> list[str]:
    return [p for p in path.split("/") if p]


def _subtree(category: Category):  # type: ignore[no-untyped-def]
    return Category.objects.filter(path__startswith=category.path)


def _next_position(parent: Category | None) -> int:
    agg = Category.objects.filter(parent=parent).aggregate(m=Max("position"))["m"]
    return 0 if agg is None else agg + 1


def _check_parent(category: Category | None, parent: Category | None) -> None:
    if parent is None:
        return
    if category is not None and parent.path.startswith(category.path):
        raise CatalogError(
            "category_cycle",
            "A category cannot be moved into itself or one of its children.",
            400,
            {"parent": "Choose a category outside this one."},
        )
    if parent.depth + 1 >= MAX_CATEGORY_DEPTH:
        raise CatalogError(
            "too_deep",
            "Categories can be nested at most 20 levels deep.",
            400,
            {"parent": "Too deep."},
        )


def _category_fields(
    data: dict[str, Any], errors: dict[str, str], *, partial: bool
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not partial or "name" in data:
        out["name"] = _text(data.get("name"), "name", errors, max_length=120, required=True)
    if "slug" in data or not partial:
        raw = data.get("slug") or out.get("name") or ""
        out["slug"] = _slug(raw, "slug", errors)
    if "description" in data:
        out["description"] = _text(
            data["description"], "description", errors, max_length=5000, multiline=True
        )
    for f, n in (("seo_title", 70), ("seo_description", 160)):
        if f in data:
            out[f] = _text(data[f], f, errors, max_length=n)
    if "is_active" in data:
        out["is_active"] = bool(data["is_active"])
    _tax_fields(data, errors, out)
    if "image" in data:
        out["image"] = None
        if data["image"]:
            out["image"] = MediaAsset.objects.filter(pk=data["image"]).first()
            if out["image"] is None:
                errors["image"] = "Choose an uploaded image."
    return out


def _tax_fields(data: dict[str, Any], errors: dict[str, str], out: dict[str, Any]) -> None:
    """GST data (Phase 11). Only fields present in ``data`` change."""
    from apps.tax.services import clean_hsn, clean_rate

    if "hsn_code" in data:
        out["hsn_code"] = clean_hsn(data["hsn_code"], "hsn_code", errors)
    if "gst_rate" in data:
        out["gst_rate"] = clean_rate(data["gst_rate"], "gst_rate", errors)


def _unique_category_slug(slug: str, exclude: Category | None = None) -> None:
    qs = Category.objects.filter(slug=slug)
    if exclude is not None:
        qs = qs.exclude(pk=exclude.pk)
    if qs.exists():
        raise CatalogError(
            "slug_taken", "Another category uses this address.", 409, {"slug": "Already used."}
        )


@transaction.atomic
def create_category(actor: User, data: dict[str, Any]) -> Category:
    errors: dict[str, str] = {}
    fields = _category_fields(data, errors, partial=False)
    parent = None
    if data.get("parent"):
        parent = Category.objects.select_for_update().filter(pk=data["parent"]).first()
        if parent is None:
            errors["parent"] = "Category not found."
    _invalid(errors)
    _check_parent(None, parent)
    _unique_category_slug(fields["slug"])
    cat = Category(parent=parent, position=_next_position(parent), path="", **fields)
    cat.depth = parent.depth + 1 if parent else 0
    cat.path = f"{parent.path if parent else ''}{cat.id.hex}/"
    cat.save()
    audit.record("catalog.category_created", actor=actor, target=cat, changes={"slug": cat.slug})
    return cat


@transaction.atomic
def update_category(actor: User, category: Category, data: dict[str, Any]) -> Category:
    category = Category.objects.select_for_update().get(pk=category.pk)
    errors: dict[str, str] = {}
    fields = _category_fields(data, errors, partial=True)
    _invalid(errors)
    if "slug" in fields:
        _unique_category_slug(fields["slug"], exclude=category)
    for k, v in fields.items():
        setattr(category, k, v)
    category.save()
    if "parent" in data:
        new_parent = None
        if data["parent"]:
            new_parent = Category.objects.filter(pk=data["parent"]).first()
            if new_parent is None:
                raise CatalogError("invalid", "Category not found.", 400, {"parent": "Not found."})
        if new_parent != category.parent:
            move_category(actor, category, new_parent)
            category.refresh_from_db()
    audit.record(
        "catalog.category_updated",
        actor=actor,
        target=category,
        changes={k: str(v) for k, v in fields.items() if k != "image"},
    )
    return category


@transaction.atomic
def move_category(
    actor: User, category: Category, parent: Category | None, position: int | None = None
) -> Category:
    """Reparent a category; the whole subtree's paths and depths move with it."""
    category = Category.objects.select_for_update().get(pk=category.pk)
    _check_parent(category, parent)
    old_path, old_depth = category.path, category.depth
    new_path = f"{parent.path if parent else ''}{category.id.hex}/"
    delta = (parent.depth + 1 if parent else 0) - old_depth
    deepest = _subtree(category).aggregate(m=Max("depth"))["m"] or old_depth
    if deepest + delta >= MAX_CATEGORY_DEPTH:
        raise CatalogError(
            "too_deep",
            "Categories can be nested at most 20 levels deep.",
            400,
            {"parent": "Too deep."},
        )
    category.parent = parent
    category.position = _next_position(parent) if position is None else position
    category.save(update_fields=["parent", "position", "updated_at"])
    with connection.cursor() as cur:
        cur.execute(
            "UPDATE catalog_category SET path = %s || substr(path, %s), depth = depth + %s "
            "WHERE tenant_id = %s AND path LIKE %s",
            [
                new_path,
                len(old_path) + 1,
                delta,
                category.tenant_id,
                old_path.replace("%", "") + "%",
            ],
        )
    _renumber(parent)
    audit.record(
        "catalog.category_moved",
        actor=actor,
        target=category,
        changes={"parent": str(parent.pk) if parent else None},
    )
    return category


def _renumber(parent: Category | None) -> None:
    for i, c in enumerate(Category.objects.filter(parent=parent).order_by("position", "name")):
        if c.position != i:
            Category.objects.filter(pk=c.pk).update(position=i)


@transaction.atomic
def reorder_category(actor: User, category: Category, direction: str) -> Category:
    """Swap with the previous / next sibling (keyboard-friendly reordering)."""
    _renumber(category.parent)
    siblings = list(
        Category.objects.select_for_update().filter(parent=category.parent).order_by("position")
    )
    idx = next(i for i, c in enumerate(siblings) if c.pk == category.pk)
    j = idx - 1 if direction == "up" else idx + 1
    if 0 <= j < len(siblings):
        a, b = siblings[idx], siblings[j]
        Category.objects.filter(pk=a.pk).update(position=b.position)
        Category.objects.filter(pk=b.pk).update(position=a.position)
    audit.record(
        "catalog.category_reordered", actor=actor, target=category, changes={"direction": direction}
    )
    category.refresh_from_db()
    return category


@transaction.atomic
def delete_category(actor: User, category: Category) -> None:
    if Category.objects.filter(parent=category).exists():
        raise CatalogError("has_children", "Move or delete the sub-categories first.", 409)
    if Product.objects.filter(primary_category=category).exists():
        raise CatalogError(
            "in_use", "Products use this as their main category. Change them first.", 409
        )
    audit.record(
        "catalog.category_deleted", actor=actor, target=category, changes={"slug": category.slug}
    )
    parent = category.parent
    category.delete()
    _renumber(parent)


@transaction.atomic
def set_category_attributes(actor: User, category: Category, attribute_ids: list[str]) -> None:
    attrs = {str(a.pk): a for a in Attribute.objects.filter(pk__in=attribute_ids)}
    missing = [i for i in attribute_ids if str(i) not in attrs]
    if missing or len(set(map(str, attribute_ids))) != len(attribute_ids):
        raise CatalogError(
            "invalid",
            "Unknown or repeated attribute.",
            400,
            {"attributes": "Unknown or repeated attribute."},
        )
    CategoryAttribute.objects.filter(category=category).delete()
    CategoryAttribute.objects.bulk_create(
        CategoryAttribute(
            category=category, attribute=attrs[str(i)], position=n, tenant_id=category.tenant_id
        )
        for n, i in enumerate(attribute_ids)
    )
    audit.record(
        "catalog.category_attributes_set",
        actor=actor,
        target=category,
        changes={"attributes": [attrs[str(i)].code for i in attribute_ids]},
    )


# ---------------------------------------------------------------------------
# Attributes
# ---------------------------------------------------------------------------
def spec_of(attr: Attribute, options: list[AttributeOption] | None = None) -> AttributeSpec:
    opts = options if options is not None else list(attr.options.all())
    return AttributeSpec(
        code=attr.code,
        name=attr.name,
        type=attr.type,
        is_required=attr.is_required,
        options=tuple(o.value for o in opts),
        units=tuple(attr.units or ()),
        default_value=attr.default_value,
        labels={o.value: o.label for o in opts},
    )


def _clean_options(raw: Any, errors: dict[str, str]) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or len(raw) > MAX_OPTIONS:
        errors["options"] = f"Give at most {MAX_OPTIONS} options."
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, o in enumerate(raw):
        if not isinstance(o, dict):
            errors[f"options[{i}]"] = "Invalid option."
            continue
        label = _text(o.get("label"), f"options[{i}].label", errors, max_length=100, required=True)
        value = slugify(o.get("value") or label)[:60]
        if not value:
            errors[f"options[{i}].value"] = "Use letters or numbers."
        elif value in seen:
            errors[f"options[{i}].value"] = "Repeated option."
        seen.add(value)
        swatch = (o.get("swatch") or "").strip().lower()
        if swatch and not HEX.match(swatch):
            errors[f"options[{i}].swatch"] = "Use a hex color like #1a2b3c."
        out.append({"value": value, "label": label, "swatch": swatch, "position": i})
    return out


_FLAG_TYPES = {
    "is_variant": ({"dropdown"}, "Only dropdown attributes can define variants."),
    "is_filterable": (
        {"dropdown", "multi_select", "boolean", "number"},
        "Only dropdown, multi-select, yes/no and number attributes can be filters.",
    ),
    "is_searchable": (
        {"text", "dropdown", "multi_select"},
        "Only text, dropdown and multi-select attributes can be searched.",
    ),
}


def _attribute_fields(
    data: dict[str, Any], attr: Attribute | None, errors: dict[str, str]
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if attr is None:
        out["code"] = slugify(data.get("code") or data.get("name") or "").replace("-", "_")[:60]
        if not out["code"]:
            errors["code"] = "Use letters or numbers."
        t = data.get("type")
        if t not in Attribute.Type.values:
            errors["type"] = "Choose a type."
        out["type"] = t
    elif "type" in data and data["type"] != attr.type:
        errors["type"] = "The type cannot change once created. Create a new attribute instead."
    t = out.get("type") or (attr.type if attr else "")
    if attr is None or "name" in data:
        out["name"] = _text(data.get("name"), "name", errors, max_length=100, required=True)
    if "help_text" in data:
        out["help_text"] = _text(data["help_text"], "help_text", errors, max_length=200)
    for flag in (
        "is_required",
        "is_searchable",
        "is_filterable",
        "is_variant",
        "is_specification",
        "is_global",
    ):
        if flag in data:
            out[flag] = bool(data[flag])
    for flag, (types, msg) in _FLAG_TYPES.items():
        on = out.get(flag, getattr(attr, flag, False) if attr else False)
        if on and t not in types:
            errors[flag] = msg
    if "units" in data or (attr is None and t == "measurement"):
        units = data.get("units") or []
        if t == "measurement":
            ok = (
                isinstance(units, list)
                and 1 <= len(units) <= 20
                and all(
                    isinstance(u, str) and re.fullmatch(r"[A-Za-z°%/²³µ]{1,12}", u) for u in units
                )
                and len(set(units)) == len(units)
            )
            if not ok:
                errors["units"] = "List 1-20 units such as cm, kg or ml."
            out["units"] = units if ok else []
        elif units:
            errors["units"] = "Only measurement attributes have units."
    return out


@transaction.atomic
def save_attribute(actor: User, attr: Attribute | None, data: dict[str, Any]) -> Attribute:
    errors: dict[str, str] = {}
    fields = _attribute_fields(data, attr, errors)
    t = fields.get("type") or (attr.type if attr else "")
    options = None
    if "options" in data:
        if t in ("dropdown", "multi_select"):
            options = _clean_options(data["options"], errors)
        elif data["options"]:
            errors["options"] = "Only dropdown and multi-select attributes have options."
    elif attr is None and t in ("dropdown", "multi_select"):
        errors["options"] = "Add at least one option."
    if options is not None and t in ("dropdown", "multi_select") and not options:
        errors.setdefault("options", "Add at least one option.")
    _invalid(errors)

    if attr is None:
        if Attribute.objects.filter(code=fields["code"]).exists():
            raise CatalogError(
                "code_taken", "Another attribute uses this code.", 409, {"code": "Already used."}
            )
        attr = Attribute(
            **fields, position=(Attribute.objects.aggregate(m=Max("position"))["m"] or 0) + 1
        )
        attr.save()
        action = "catalog.attribute_created"
    else:
        if fields.get("is_variant") is False and attr.is_variant and _variant_users(attr).exists():
            raise CatalogError(
                "in_use",
                "Products use this attribute for their variants.",
                409,
                {"is_variant": "In use by variable products."},
            )
        for k, v in fields.items():
            setattr(attr, k, v)
        attr.save()
        action = "catalog.attribute_updated"

    if options is not None:
        _replace_options(attr, options)
    attr = Attribute.objects.prefetch_related("options").get(pk=attr.pk)
    if "default_value" in data:
        default = data["default_value"]
        if default in (None, "", []):
            attr.default_value = None
        else:
            try:
                attr.default_value = clean_value(spec_of(attr), default)
            except AttributeValueError as exc:
                raise CatalogError(
                    "invalid", exc.message, 400, {"default_value": exc.message}
                ) from exc
        attr.save(update_fields=["default_value", "updated_at"])
    audit.record(action, actor=actor, target=attr, changes={"code": attr.code})
    return attr


def _variant_users(attr: Attribute):  # type: ignore[no-untyped-def]
    return Product.objects.filter(variant_attributes__contains=[attr.code])


def _replace_options(attr: Attribute, options: list[dict[str, Any]]) -> None:
    existing = {o.value: o for o in attr.options.all()}
    keep = {o["value"] for o in options}
    removed = [v for v in existing if v not in keep]
    if removed:
        if attr.type == "multi_select":
            used = Q()
            for v in removed:
                used |= Q(**{f"attributes__{attr.code}__contains": [v]})
            in_use = Product.objects.filter(used).exists()
        else:
            in_use = (
                Product.objects.filter(**{f"attributes__{attr.code}__in": removed}).exists()
                or ProductVariant.objects.filter(**{f"options__{attr.code}__in": removed}).exists()
            )
        if in_use:
            raise CatalogError(
                "in_use",
                "Products use an option you removed. Change those products first.",
                409,
                {"options": "Option in use: " + ", ".join(removed)},
            )
        AttributeOption.objects.filter(attribute=attr, value__in=removed).delete()
    for o in options:
        cur = existing.get(o["value"])
        if cur is None:
            AttributeOption.objects.create(attribute=attr, tenant_id=attr.tenant_id, **o)
        else:
            for k in ("label", "swatch", "position"):
                setattr(cur, k, o[k])
            cur.save()


@transaction.atomic
def delete_attribute(actor: User, attr: Attribute) -> None:
    used = (
        Product.objects.filter(attributes__has_key=attr.code).exists()
        or _variant_users(attr).exists()
    )
    if used:
        raise CatalogError(
            "in_use", "Products have values for this attribute. Remove them first.", 409
        )
    audit.record("catalog.attribute_deleted", actor=actor, target=attr, changes={"code": attr.code})
    attr.delete()


def applicable_attributes(category_ids: list[Any]) -> list[Attribute]:
    """Global attributes plus those assigned to the categories or any of their ancestors."""
    ancestor_pks: set[uuid.UUID] = set()
    for path in Category.objects.filter(pk__in=category_ids).values_list("path", flat=True):
        ancestor_pks.update(uuid.UUID(hex=h) for h in _ancestor_ids(path))
    links = (
        CategoryAttribute.objects.filter(category_id__in=ancestor_pks)
        .select_related("attribute", "category")
        .order_by("category__depth", "position")
    )
    out: dict[Any, Attribute] = {a.pk: a for a in Attribute.objects.filter(is_global=True)}
    for link in links:
        out.setdefault(link.attribute_id, link.attribute)
    attrs = list(out.values())
    opts: dict[Any, list[AttributeOption]] = {}
    for o in AttributeOption.objects.filter(attribute_id__in=[a.pk for a in attrs]):
        opts.setdefault(o.attribute_id, []).append(o)
    for a in attrs:
        a._opts = sorted(opts.get(a.pk, []), key=lambda o: (o.position, o.label))  # type: ignore[attr-defined]
    return attrs


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------
def enforce_product_limit(tenant_id: Any, adding: int = 1) -> None:
    sub = current_subscription(Tenant.objects.get(pk=tenant_id))
    if sub is None or sub.plan.max_products is None:
        return
    if Product.objects.count() + adding > sub.plan.max_products:
        raise CatalogError(
            "plan_limit",
            f"Your plan allows {sub.plan.max_products} products. Upgrade to add more.",
            409,
        )


@dataclass
class _Variant:
    id: str | None
    sku: str
    barcode: str
    price: Decimal
    compare_at_price: Decimal | None
    cost: Decimal | None
    weight_grams: int | None
    length_cm: int | None
    width_cm: int | None
    height_cm: int | None
    options: dict[str, str]
    is_default: bool
    is_active: bool
    track_inventory: bool
    media: list[str]


def _clean_flags(data: dict[str, Any], errors: dict[str, str]) -> dict[str, Any]:
    t = data.get("type", Product.Type.SIMPLE)
    if t not in Product.Type.values:
        errors["type"] = "Choose simple, variable or bundle."
    f = data.get("fulfilment", Product.Fulfilment.PHYSICAL)
    if f not in Product.Fulfilment.values:
        errors["fulfilment"] = "Choose physical, digital or service."
    out: dict[str, Any] = {"type": t, "fulfilment": f}
    out["is_downloadable"] = bool(data.get("is_downloadable"))
    if out["is_downloadable"] and f != Product.Fulfilment.DIGITAL:
        errors["is_downloadable"] = "Only digital products can be downloadable."
    out["is_subscription"] = bool(data.get("is_subscription"))
    out["subscription_interval"] = ""
    out["subscription_interval_count"] = None
    out["subscription_cycles"] = None
    if out["is_subscription"]:
        if data.get("subscription_interval") not in Product.Interval.values:
            errors["subscription_interval"] = "Choose day, week, month or year."
        else:
            out["subscription_interval"] = data["subscription_interval"]
        count = data.get("subscription_interval_count") or 1
        if not isinstance(count, int) or not 1 <= count <= 12:
            errors["subscription_interval_count"] = "Between 1 and 12."
        else:
            out["subscription_interval_count"] = count
        cycles = data.get("subscription_cycles")
        if cycles not in (None, ""):
            if not isinstance(cycles, int) or not 1 <= cycles <= 999:
                errors["subscription_cycles"] = "Between 1 and 999, or empty for until cancelled."
            else:
                out["subscription_cycles"] = cycles
    out["is_customizable"] = bool(data.get("is_customizable"))
    out["is_made_to_order"] = bool(data.get("is_made_to_order"))
    out["lead_time_days"] = None
    if out["is_made_to_order"]:
        lead = data.get("lead_time_days")
        if not isinstance(lead, int) or not 1 <= lead <= 365:
            errors["lead_time_days"] = "Between 1 and 365 days."
        else:
            out["lead_time_days"] = lead
    deposit = data.get("deposit_percent", 0)
    if deposit in (None, ""):
        deposit = 0
    if not isinstance(deposit, int) or isinstance(deposit, bool) or not 0 <= deposit <= 90:
        errors["deposit_percent"] = "Between 0 (pay in full) and 90%."
    else:
        out["deposit_percent"] = deposit
    return out


def _clean_variants(
    raw: Any,
    product_type: str,
    variant_specs: dict[str, AttributeSpec],
    known_assets: set[str],
    errors: dict[str, str],
) -> list[_Variant]:
    if not isinstance(raw, list) or not raw:
        errors["variants"] = "Add at least one variant."
        return []
    if len(raw) > MAX_VARIANTS:
        errors["variants"] = f"At most {MAX_VARIANTS} variants."
        return []
    if product_type != Product.Type.VARIABLE and len(raw) != 1:
        errors["variants"] = "Simple products and bundles have exactly one variant."
        return []
    out: list[_Variant] = []
    skus: set[str] = set()
    barcodes: set[str] = set()
    combos: set[tuple[str, ...]] = set()
    for i, v in enumerate(raw):
        p = f"variants[{i}]"
        if not isinstance(v, dict):
            errors[p] = "Invalid variant."
            continue
        sku = str(v.get("sku") or "").strip()
        if not SKU.match(sku):
            errors[f"{p}.sku"] = "Use 1-64 letters, numbers, dots, dashes or slashes."
        elif sku.upper() in skus:
            errors[f"{p}.sku"] = "Repeated SKU."
        skus.add(sku.upper())
        barcode = str(v.get("barcode") or "").strip()
        if barcode and not BARCODE.match(barcode):
            errors[f"{p}.barcode"] = "Use letters, numbers or dashes."
        elif barcode and barcode in barcodes:
            errors[f"{p}.barcode"] = "Repeated barcode."
        if barcode:
            barcodes.add(barcode)
        price = _money(v.get("price"), f"{p}.price", errors, required=True)
        compare = _money(v.get("compare_at_price"), f"{p}.compare_at_price", errors, required=False)
        if compare is not None and price is not None and compare <= price:
            errors[f"{p}.compare_at_price"] = "Must be higher than the price."
        cost = _money(v.get("cost"), f"{p}.cost", errors, required=False)
        weight = v.get("weight_grams")
        if weight in ("", None):
            weight = None
        elif not isinstance(weight, int) or not 0 <= weight <= 10_000_000:
            errors[f"{p}.weight_grams"] = "Weight in grams, up to 10,000 kg."
            weight = None
        dims: dict[str, int | None] = {}
        for dim in ("length_cm", "width_cm", "height_cm"):
            size = v.get(dim)
            if size in ("", None):
                dims[dim] = None
            elif not isinstance(size, int) or isinstance(size, bool) or not 1 <= size <= 1000:
                errors[f"{p}.{dim}"] = "Whole centimetres, from 1 to 1000."
                dims[dim] = None
            else:
                dims[dim] = size
        options = v.get("options") or {}
        clean_opts: dict[str, str] = {}
        if product_type == Product.Type.VARIABLE:
            if not isinstance(options, dict) or set(options) != set(variant_specs):
                errors[f"{p}.options"] = "Choose a value for each variant attribute."
            else:
                for code, spec in variant_specs.items():
                    if options[code] not in spec.options:
                        errors[f"{p}.options.{code}"] = "Choose one of the options."
                    clean_opts[code] = options[code]
                combo = tuple(clean_opts[c] for c in variant_specs)
                if combo in combos:
                    errors[f"{p}.options"] = "Another variant has the same options."
                combos.add(combo)
        elif options:
            errors[f"{p}.options"] = "Only variable products have variant options."
        media = v.get("media") or []
        if (
            not isinstance(media, list)
            or len(media) > 10
            or any(str(m) not in known_assets for m in media)
        ):
            errors[f"{p}.media"] = "Choose up to 10 uploaded images."
            media = []
        out.append(
            _Variant(
                id=str(v["id"]) if v.get("id") else None,
                sku=sku,
                barcode=barcode,
                price=price or Decimal("0"),
                compare_at_price=compare,
                cost=cost,
                weight_grams=weight,
                length_cm=dims["length_cm"],
                width_cm=dims["width_cm"],
                height_cm=dims["height_cm"],
                options=clean_opts,
                is_default=bool(v.get("is_default")),
                is_active=v.get("is_active", True) is not False,
                track_inventory=v.get("track_inventory", True) is not False,
                media=[str(m) for m in media],
            )
        )
    defaults = [v for v in out if v.is_default]
    if len(defaults) > 1:
        errors["variants"] = "Only one variant can be the default."
    elif out and not defaults:
        out[0].is_default = True
    return out


def _unique_product_slug(slug: str, exclude: Product | None) -> None:
    qs = Product.objects.filter(slug=slug)
    if exclude is not None:
        qs = qs.exclude(pk=exclude.pk)
    if qs.exists():
        raise CatalogError(
            "slug_taken", "Another product uses this address.", 409, {"slug": "Already used."}
        )


def _free_slug(base: str) -> str:
    slug, n = base, 2
    while Product.objects.filter(slug=slug).exists():
        slug = f"{base[:190]}-{n}"
        n += 1
    return slug


@transaction.atomic
def save_product(
    actor: User, product: Product | None, data: dict[str, Any], *, publish_allowed: bool = False
) -> Product:
    """Create or fully replace a product with its variants, media, bundle items and fields."""
    if product is None:
        enforce_product_limit(actor.tenant_id)
    else:
        product = Product.objects.select_for_update().get(pk=product.pk)
    errors: dict[str, str] = {}

    name = _text(data.get("name"), "name", errors, max_length=200, required=True)
    slug = _slug(data.get("slug") or name, "slug", errors)
    brand = _text(data.get("brand"), "brand", errors, max_length=100)
    description = _text(
        data.get("description"), "description", errors, max_length=10000, multiline=True
    )
    seo_title = _text(data.get("seo_title"), "seo_title", errors, max_length=70)
    seo_description = _text(data.get("seo_description"), "seo_description", errors, max_length=160)
    flags = _clean_flags(data, errors)
    tax_fields: dict[str, Any] = {}  # kept as they are when a client does not send them
    _tax_fields(data, errors, tax_fields)

    status = data.get("status", product.status if product else Product.Status.DRAFT)
    if status not in Product.Status.values:
        errors["status"] = "Choose draft, active or archived."
    old_status = product.status if product else Product.Status.DRAFT
    if (
        (status == Product.Status.ACTIVE) != (old_status == Product.Status.ACTIVE)
        and not publish_allowed  # sellers: going live is gated by product approval instead
        and not has_permission(actor, "catalog.product.publish")
    ):
        raise CatalogError("forbidden", "You cannot publish or unpublish products.", 403)

    # Categories
    primary = None
    if data.get("primary_category"):
        primary = Category.objects.filter(pk=data["primary_category"]).first()
        if primary is None:
            errors["primary_category"] = "Category not found."
    extra_ids = [str(c) for c in (data.get("categories") or [])]
    extra = list(Category.objects.filter(pk__in=extra_ids))
    if len(extra) != len(set(extra_ids)):
        errors["categories"] = "Unknown category."
    category_ids = [c.pk for c in ([primary] if primary else []) + extra]

    # Attributes
    applicable = applicable_attributes(category_ids)
    specs = {a.code: spec_of(a, a._opts) for a in applicable}  # type: ignore[attr-defined]
    variant_codes = data.get("variant_attributes") or []
    variant_specs: dict[str, AttributeSpec] = {}
    if flags["type"] == Product.Type.VARIABLE:
        by_code = {a.code: a for a in applicable}
        if (
            not isinstance(variant_codes, list)
            or not 1 <= len(variant_codes) <= MAX_VARIANT_ATTRIBUTES
            or len(set(variant_codes)) != len(variant_codes)
        ):
            errors["variant_attributes"] = "Choose 1 to 3 variant attributes."
        else:
            for code in variant_codes:
                a = by_code.get(code)
                if a is None or not a.is_variant:
                    errors["variant_attributes"] = (
                        f"'{code}' is not a variant attribute of this product's categories."
                    )
                else:
                    variant_specs[code] = specs[code]
    elif variant_codes:
        errors["variant_attributes"] = "Only variable products have variant attributes."
    product_specs = {c: s for c, s in specs.items() if c not in variant_specs}

    known_assets = {str(pk) for pk in MediaAsset.objects.values_list("pk", flat=True)}
    known_docs = {str(pk) for pk in Document.objects.values_list("pk", flat=True)}
    attributes, attr_errors = clean_values(
        product_specs,
        data.get("attributes") or {},
        known_assets=known_assets,
        known_documents=known_docs,
        enforce_required=status == Product.Status.ACTIVE,
    )
    errors.update(attr_errors)

    variants = _clean_variants(
        data.get("variants"), flags["type"], variant_specs, known_assets, errors
    )

    # Media
    media_raw = data.get("media") or []
    media: list[tuple[str, str]] = []
    if not isinstance(media_raw, list) or len(media_raw) > MAX_MEDIA:
        errors["media"] = f"At most {MAX_MEDIA} images."
    else:
        for i, m in enumerate(media_raw):
            asset = str((m or {}).get("asset") or "") if isinstance(m, dict) else ""
            if asset not in known_assets:
                errors[f"media[{i}]"] = "Choose an uploaded image."
                continue
            alt = _text(m.get("alt"), f"media[{i}].alt", errors, max_length=200)
            media.append((asset, alt))

    # Bundle items
    bundle: list[tuple[ProductVariant, int]] = []
    items_raw = data.get("bundle_items") or []
    if flags["type"] == Product.Type.BUNDLE:
        if not isinstance(items_raw, list) or not 1 <= len(items_raw) <= MAX_BUNDLE_ITEMS:
            errors["bundle_items"] = f"Add 1 to {MAX_BUNDLE_ITEMS} items."
        else:
            seen: set[str] = set()
            for i, it in enumerate(items_raw):
                vid = str((it or {}).get("variant") or "") if isinstance(it, dict) else ""
                var = (
                    ProductVariant.objects.select_related("product").filter(pk=vid or None).first()
                )
                qty = it.get("quantity", 1) if isinstance(it, dict) else 0
                if var is None:
                    errors[f"bundle_items[{i}].variant"] = "Product variant not found."
                elif var.product.type == Product.Type.BUNDLE or (
                    product and var.product_id == product.pk
                ):
                    errors[f"bundle_items[{i}].variant"] = "A bundle cannot contain a bundle."
                elif vid in seen:
                    errors[f"bundle_items[{i}].variant"] = "Repeated item."
                if not isinstance(qty, int) or not 1 <= qty <= 99:
                    errors[f"bundle_items[{i}].quantity"] = "Between 1 and 99."
                seen.add(vid)
                if var is not None:
                    bundle.append((var, qty if isinstance(qty, int) else 1))
    elif items_raw:
        errors["bundle_items"] = "Only bundles have items."

    # Customization fields
    custom: list[dict[str, Any]] = []
    custom_raw = data.get("customization_fields") or []
    if flags["is_customizable"]:
        if not isinstance(custom_raw, list) or not 1 <= len(custom_raw) <= MAX_CUSTOMIZATION_FIELDS:
            errors["customization_fields"] = f"Add 1 to {MAX_CUSTOMIZATION_FIELDS} fields."
        else:
            for i, c in enumerate(custom_raw):
                c = c if isinstance(c, dict) else {}
                label = _text(
                    c.get("label"),
                    f"customization_fields[{i}].label",
                    errors,
                    max_length=100,
                    required=True,
                )
                kind = c.get("kind", "text")
                if kind not in CustomizationField.Kind.values:
                    errors[f"customization_fields[{i}].kind"] = "Choose single or multiple lines."
                ml = c.get("max_length", 100)
                if not isinstance(ml, int) or not 1 <= ml <= 500:
                    errors[f"customization_fields[{i}].max_length"] = "Between 1 and 500."
                custom.append(
                    {
                        "label": label,
                        "kind": kind,
                        "is_required": bool(c.get("is_required")),
                        "max_length": ml if isinstance(ml, int) else 100,
                        "position": i,
                    }
                )
    elif custom_raw:
        errors["customization_fields"] = "Turn on customization to add fields."

    if status == Product.Status.ACTIVE:
        if not any(v.is_active for v in variants):
            errors.setdefault("variants", "An active product needs at least one active variant.")
        if flags["is_downloadable"] and (product is None or not product.files.exists()):
            errors.setdefault("status", "Upload the downloadable file before activating.")
    _invalid(errors)
    _unique_product_slug(slug, product)
    _check_identifier_conflicts(product, variants)

    fields = dict(
        name=name,
        slug=slug,
        brand=brand,
        description=description,
        seo_title=seo_title,
        seo_description=seo_description,
        status=status,
        primary_category=primary,
        attributes=attributes,
        variant_attributes=list(variant_specs),
        **flags,
        **tax_fields,
    )
    created = product is None
    if product is None:
        product = Product(created_by_id=actor.pk, **fields)
    else:
        for k, v in fields.items():
            setattr(product, k, v)
    if status == Product.Status.ACTIVE and product.published_at is None:
        product.published_at = timezone.now()
    product.save()

    ProductCategory.objects.filter(product=product).delete()
    ProductCategory.objects.bulk_create(
        ProductCategory(product=product, category=c, tenant_id=product.tenant_id)
        for c in {c.pk: c for c in ([primary] if primary else []) + extra}.values()
    )
    _write_variants(product, variants)
    ProductMedia.objects.filter(product=product, variant__isnull=True).delete()
    ProductMedia.objects.bulk_create(
        ProductMedia(product=product, asset_id=a, alt=alt, position=i, tenant_id=product.tenant_id)
        for i, (a, alt) in enumerate(media)
    )
    BundleItem.objects.filter(bundle=product).delete()
    BundleItem.objects.bulk_create(
        BundleItem(bundle=product, variant=v, quantity=q, position=i, tenant_id=product.tenant_id)
        for i, (v, q) in enumerate(bundle)
    )
    CustomizationField.objects.filter(product=product).delete()
    CustomizationField.objects.bulk_create(
        CustomizationField(product=product, tenant_id=product.tenant_id, **c) for c in custom
    )
    refresh_derived(product, specs)
    audit.record(
        "catalog.product_created" if created else "catalog.product_updated",
        actor=actor,
        target=product,
        changes={"slug": product.slug, "status": product.status},
    )
    from apps.webhooks.events import on_product

    on_product(product, created=created)
    return product


def _check_identifier_conflicts(product: Product | None, variants: list[_Variant]) -> None:
    others = ProductVariant.objects.all()
    if product is not None:
        others = others.exclude(product=product)
    skus = [v.sku.upper() for v in variants]
    clash = [s for s in others.values_list("sku", flat=True) if s.upper() in skus]
    fields: dict[str, str] = {}
    for i, v in enumerate(variants):
        if v.sku.upper() in {c.upper() for c in clash}:
            fields[f"variants[{i}].sku"] = "Another product uses this SKU."
    codes = [v.barcode for v in variants if v.barcode]
    if codes:
        taken = set(others.filter(barcode__in=codes).values_list("barcode", flat=True))
        for i, v in enumerate(variants):
            if v.barcode in taken:
                fields[f"variants[{i}].barcode"] = "Another product uses this barcode."
    if fields:
        raise CatalogError("identifier_taken", "SKU or barcode already used.", 409, fields)


def _write_variants(product: Product, variants: list[_Variant]) -> None:
    existing = {str(v.pk): v for v in ProductVariant.objects.filter(product=product)}
    keep = {v.id for v in variants if v.id}
    unknown = keep - set(existing)
    if unknown:
        raise CatalogError(
            "invalid",
            "A variant does not belong to this product.",
            400,
            {"variants": "Unknown variant."},
        )
    removed = [pk for pk in existing if pk not in keep]
    if removed and BundleItem.objects.filter(variant_id__in=removed).exists():
        raise CatalogError(
            "in_use",
            "A removed variant is part of a bundle. Remove it there first.",
            409,
            {"variants": "Used in a bundle."},
        )
    try:
        with transaction.atomic():
            ProductVariant.objects.filter(pk__in=removed).delete()
    except ProtectedError as exc:
        raise CatalogError(
            "has_stock_history",
            "A removed variant has stock history. Deactivate it instead of removing it.",
            409,
            {"variants": "Has stock history."},
        ) from exc
    # Release unique values first so variants can swap SKUs / barcodes / default within one save.
    for pk, v in existing.items():
        if pk in keep:
            ProductVariant.objects.filter(pk=pk).update(
                sku=f"~{v.pk.hex}", barcode="", is_default=False
            )
    try:
        with transaction.atomic():
            for pos, v in enumerate(variants):
                values = dict(
                    sku=v.sku,
                    barcode=v.barcode,
                    price=v.price,
                    compare_at_price=v.compare_at_price,
                    cost=v.cost,
                    weight_grams=v.weight_grams,
                    length_cm=v.length_cm,
                    width_cm=v.width_cm,
                    height_cm=v.height_cm,
                    options=v.options,
                    position=pos,
                    is_default=v.is_default,
                    is_active=v.is_active,
                    track_inventory=v.track_inventory,
                )
                if v.id:
                    ProductVariant.objects.filter(pk=v.id).update(**values)
                    obj = existing[v.id]
                else:
                    obj = ProductVariant.objects.create(product=product, **values)
                ProductMedia.objects.filter(variant=obj).delete()
                ProductMedia.objects.bulk_create(
                    ProductMedia(
                        product=product,
                        variant=obj,
                        asset_id=a,
                        position=i,
                        tenant_id=product.tenant_id,
                    )
                    for i, a in enumerate(v.media)
                )
    except IntegrityError as exc:  # concurrent writer took a SKU / barcode
        raise CatalogError("identifier_taken", "SKU or barcode already used.", 409) from exc


def refresh_derived(product: Product, specs: dict[str, AttributeSpec] | None = None) -> None:
    """Recompute the price range and full-text search vector."""
    agg = ProductVariant.objects.filter(product=product, is_active=True).aggregate(
        lo=Min("price"), hi=Max("price")
    )
    if specs is None:
        ids = list(
            ProductCategory.objects.filter(product=product).values_list("category_id", flat=True)
        )
        specs = {a.code: spec_of(a, a._opts) for a in applicable_attributes(ids)}  # type: ignore[attr-defined]
    searchable_codes = set(
        Attribute.objects.filter(is_searchable=True, code__in=list(specs)).values_list(
            "code", flat=True
        )
    )
    attr_text = " ".join(
        display_value(specs[c], v)
        for c, v in product.attributes.items()
        if c in searchable_codes and c in specs
    )
    skus = " ".join(ProductVariant.objects.filter(product=product).values_list("sku", flat=True))
    with connection.cursor() as cur:
        cur.execute(
            "UPDATE catalog_product SET price_min = %s, price_max = %s, search_vector = "
            "setweight(to_tsvector('simple', %s), 'A') || setweight(to_tsvector('simple', %s), 'B')"
            " || setweight(to_tsvector('simple', %s), 'C') WHERE id = %s",
            [
                agg["lo"],
                agg["hi"],
                product.name,
                f"{product.brand} {skus} {attr_text}",
                product.description[:5000],
                product.pk,
            ],
        )


@transaction.atomic
def duplicate_product(actor: User, product: Product) -> Product:
    enforce_product_limit(actor.tenant_id)
    src = Product.objects.get(pk=product.pk)
    variants = list(src.variants.all())
    media = list(ProductMedia.objects.filter(product=src, variant__isnull=True))
    categories = list(
        ProductCategory.objects.filter(product=src).values_list("category_id", flat=True)
    )
    items = list(src.bundle_items.all())
    custom = list(src.customization_fields.all())
    skip = {"id", "created_at", "updated_at", "search_vector", "tenant"}
    values = {
        f.attname: getattr(src, f.attname)
        for f in Product._meta.concrete_fields
        if f.name not in skip
    }
    values.update(
        name=f"{src.name} (copy)"[:200],
        slug=_free_slug(f"{src.slug}-copy"[:190]),
        status=Product.Status.DRAFT,
        published_at=None,
        created_by_id=actor.pk,
    )
    copy = Product.objects.create(**values)
    ProductCategory.objects.bulk_create(
        ProductCategory(product=copy, category_id=c, tenant_id=copy.tenant_id) for c in categories
    )
    for v in variants:
        base = f"{v.sku}-COPY"[:60]
        sku, n = base, 2
        while ProductVariant.objects.filter(sku__iexact=sku).exists():
            sku = f"{base}{n}"
            n += 1
        ProductVariant.objects.create(
            product=copy,
            sku=sku,
            barcode="",
            price=v.price,
            compare_at_price=v.compare_at_price,
            cost=v.cost,
            weight_grams=v.weight_grams,
            length_cm=v.length_cm,
            width_cm=v.width_cm,
            height_cm=v.height_cm,
            options=v.options,
            position=v.position,
            is_default=v.is_default,
            is_active=v.is_active,
            track_inventory=v.track_inventory,
        )
    ProductMedia.objects.bulk_create(
        ProductMedia(
            product=copy,
            asset_id=m.asset_id,
            alt=m.alt,
            position=m.position,
            tenant_id=copy.tenant_id,
        )
        for m in media
    )
    BundleItem.objects.bulk_create(
        BundleItem(
            bundle=copy,
            variant_id=i.variant_id,
            quantity=i.quantity,
            position=i.position,
            tenant_id=copy.tenant_id,
        )
        for i in items
    )
    CustomizationField.objects.bulk_create(
        CustomizationField(
            product=copy,
            label=c.label,
            kind=c.kind,
            is_required=c.is_required,
            max_length=c.max_length,
            position=c.position,
            tenant_id=copy.tenant_id,
        )
        for c in custom
    )
    refresh_derived(copy)
    audit.record(
        "catalog.product_duplicated", actor=actor, target=copy, changes={"source": str(src.pk)}
    )
    from apps.webhooks.events import on_product

    on_product(copy, created=True)
    return copy


BULK_ACTIONS = {"activate", "draft", "archive", "delete"}


@transaction.atomic
def bulk_update(actor: User, products: list[Product], action: str) -> int:
    if action not in BULK_ACTIONS:
        raise CatalogError("invalid", "Unknown action.", 400, {"action": "Unknown action."})
    if action == "delete":
        ids = [p.pk for p in products]
        if (
            BundleItem.objects.filter(variant__product_id__in=ids)
            .exclude(bundle_id__in=ids)
            .exists()
        ):
            raise CatalogError(
                "in_use", "Some products are part of a bundle. Remove them there first.", 409
            )
        for p in products:
            audit.record("catalog.product_deleted", actor=actor, target=p, changes={"slug": p.slug})
        BundleItem.objects.filter(bundle_id__in=ids).delete()
        try:
            with transaction.atomic():
                Product.objects.filter(pk__in=ids).delete()
        except ProtectedError as exc:
            raise CatalogError(
                "has_stock_history",
                "Products with stock history cannot be deleted. Archive them instead.",
                409,
            ) from exc
        return len(ids)
    status = {
        "activate": Product.Status.ACTIVE,
        "draft": Product.Status.DRAFT,
        "archive": Product.Status.ARCHIVED,
    }[action]
    touches_active = action == "activate" or any(
        p.status == Product.Status.ACTIVE for p in products
    )
    if touches_active and not has_permission(actor, "catalog.product.publish"):
        raise CatalogError("forbidden", "You cannot publish or unpublish products.", 403)
    if status == Product.Status.ACTIVE:
        blocked = [
            p.name
            for p in products
            if not p.variants.filter(is_active=True).exists()
            or (p.is_downloadable and not p.files.exists())
        ]
        if blocked:
            raise CatalogError("not_ready", "Not ready to activate: " + ", ".join(blocked[:5]), 409)
    now = timezone.now()
    for p in products:
        p.status = status
        if status == Product.Status.ACTIVE and p.published_at is None:
            p.published_at = now
        p.save(update_fields=["status", "published_at", "updated_at"])
        audit.record(
            "catalog.product_status_changed", actor=actor, target=p, changes={"status": status}
        )
        from apps.webhooks.events import on_product

        on_product(p, created=False)
    return len(products)


def variant_matrix(
    product_name: str,
    base_sku: str,
    selections: dict[str, list[str]],
    specs: dict[str, AttributeSpec],
    price: Any,
) -> list[dict[str, Any]]:
    """All combinations of the chosen options, as unsaved variant rows for the editor."""
    errors: dict[str, str] = {}
    if not selections or len(selections) > MAX_VARIANT_ATTRIBUTES:
        errors["options"] = "Choose options for 1 to 3 variant attributes."
    for code, values in selections.items():
        spec = specs.get(code)
        if spec is None:
            errors[f"options.{code}"] = "Not a variant attribute."
        elif not values or any(v not in spec.options for v in values):
            errors[f"options.{code}"] = "Choose at least one valid option."
    _invalid(errors)
    total = 1
    for values in selections.values():
        total *= len(values)
    if total > MAX_VARIANTS:
        raise CatalogError(
            "too_many",
            f"That makes {total} variants; the maximum is {MAX_VARIANTS}.",
            400,
            {"options": "Too many combinations."},
        )
    p = _money(price, "price", errors, required=False)
    _invalid(errors)
    base = (
        re.sub(r"[^A-Za-z0-9-]+", "-", base_sku or slugify(product_name) or "SKU")
        .strip("-")
        .upper()[:30]
    )
    codes = list(selections)
    rows = []
    for combo in itertools.product(*(selections[c] for c in codes)):
        suffix = "-".join(re.sub(r"[^A-Za-z0-9]+", "", v).upper()[:8] for v in combo)
        rows.append(
            {
                "sku": f"{base}-{suffix}"[:64],
                "barcode": "",
                "price": str(p) if p is not None else "",
                "compare_at_price": None,
                "cost": None,
                "weight_grams": None,
                "length_cm": None,
                "width_cm": None,
                "height_cm": None,
                "options": dict(zip(codes, combo, strict=True)),
                "is_default": False,
                "is_active": True,
                "track_inventory": True,
                "media": [],
            }
        )
    if rows:
        rows[0]["is_default"] = True
    return rows


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------
FILE_TYPES = {
    ".pdf": "application/pdf",
    ".zip": "application/zip",
    ".epub": "application/epub+zip",
    ".mp3": "audio/mpeg",
    ".mp4": "video/mp4",
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def _ext(name: str) -> str:
    return ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""


@transaction.atomic
def upload_product_file(actor: User, product: Product, upload: Any) -> ProductFile:
    if not product.is_downloadable:
        raise CatalogError("not_downloadable", "Mark the product as downloadable first.", 400)
    if product.files.count() >= 10:
        raise CatalogError("too_many", "At most 10 files per product.", 400)
    ext = _ext(upload.name or "")
    if ext not in FILE_TYPES:
        raise CatalogError(
            "unsupported_format",
            "This file type is not allowed.",
            400,
            {"file": "Allowed: " + ", ".join(sorted(FILE_TYPES))},
        )
    if upload.size > settings.CATALOG_FILE_MAX_BYTES:
        mb = settings.CATALOG_FILE_MAX_BYTES // (1024 * 1024)
        raise CatalogError(
            "too_large", f"Files can be at most {mb} MB.", 400, {"file": "Too large."}
        )
    f = ProductFile(
        product=product,
        name=(upload.name or "file")[:255],
        content_type=FILE_TYPES[ext],
        size=upload.size,
        created_by_id=actor.pk,
    )
    f.file.save(f"file{ext}", upload, save=False)
    f.save()
    audit.record(
        "catalog.product_file_uploaded", actor=actor, target=product, changes={"name": f.name}
    )
    return f


@transaction.atomic
def upload_document(actor: User, upload: Any) -> Document:
    if upload.size > settings.CATALOG_DOCUMENT_MAX_BYTES:
        raise CatalogError(
            "too_large", "Documents can be at most 10 MB.", 400, {"file": "Too large."}
        )
    data = upload.read()
    if _ext(upload.name or "") != ".pdf" or not data.startswith(b"%PDF-"):
        raise CatalogError(
            "unsupported_format", "Upload a PDF document.", 400, {"file": "Not a PDF."}
        )
    doc = Document(
        name=(upload.name or "document.pdf")[:255], size=len(data), created_by_id=actor.pk
    )
    doc.file.save("document.pdf", ContentFile(data), save=False)
    doc.save()
    audit.record("catalog.document_uploaded", actor=actor, target=doc, changes={"name": doc.name})
    return doc
