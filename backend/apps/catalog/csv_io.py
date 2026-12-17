"""Product CSV export and import (Phase 11).

One row per variant; the rows of a product share its ``handle`` (the product's address, its slug).
Product columns (name, type, category, attributes...) are read from the product's first row that
has a ``name``. Rows without a name only add or change variants, so a variant can be added to an
existing product with just handle, SKU, price and options.

Import matches by SKU. An existing SKU updates its variant and product; a new SKU is added to the
product with the same handle, or creates a new product. Each product is saved through
``services.save_product``, the same validation as the product editor. A missing column keeps
the current value, and an empty cell clears an optional value. Variants, images, extra categories,
bundle items and personalisation fields that the CSV does not mention are kept.

The dry run saves each product inside a savepoint that is then rolled back, so it reports exactly
what applying would do, without writing anything.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import transaction

from apps.accounts.models import User
from apps.catalog import services
from apps.catalog.models import Attribute, Category, Product, ProductVariant

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20_000

BASE_COLUMNS = [
    "handle",
    "name",
    "type",
    "fulfilment",
    "status",
    "brand",
    "description",
    "category",
    "hsn_code",
    "gst_rate",
    "seo_title",
    "seo_description",
    "sku",
    "barcode",
    "price",
    "compare_at_price",
    "cost",
    "weight_grams",
    "length_cm",
    "width_cm",
    "height_cm",
    "is_default",
    "is_active",
]
PRODUCT_COLUMNS = {
    "name",
    "type",
    "fulfilment",
    "status",
    "brand",
    "description",
    "category",
    "hsn_code",
    "gst_rate",
    "seo_title",
    "seo_description",
}
VARIANT_COLUMNS = {
    "sku",
    "barcode",
    "price",
    "compare_at_price",
    "cost",
    "weight_grams",
    "length_cm",
    "width_cm",
    "height_cm",
    "is_default",
    "is_active",
}
TRUE = {"yes", "y", "true", "1"}
FALSE = {"no", "n", "false", "0", ""}


class ImportFileError(Exception):
    """The file as a whole cannot be read."""


def safe_cell(value: Any) -> Any:
    """CSV injection guard: text starting with = + - @ is prefixed with a quote."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _unquote(value: str) -> str:
    """Undo ``safe_cell`` on import, so exported files round-trip."""
    if value[:2] in ("'=", "'+", "'-", "'@"):
        return value[1:]
    return value


# ---------------------------------------------------------------------------
# Attribute values <-> cells
# ---------------------------------------------------------------------------
def _num(v: Any) -> str:
    d = Decimal(str(v))
    return f"{d.normalize():f}" if d == d.to_integral() else str(v)


def to_cell(attr_type: str, value: Any) -> str:
    if value is None or value == "" or value == []:
        return ""
    if attr_type == "multi_select":
        return "|".join(str(v) for v in value)
    if attr_type == "boolean":
        return "yes" if value else "no"
    if attr_type == "number":
        return _num(value)
    if attr_type == "measurement":
        return f"{_num(value['value'])} {value['unit']}"
    if attr_type == "range":
        return f"{_num(value['min'])}..{_num(value['max'])}"
    return str(value)


def _number(raw: str) -> Any:
    try:
        d = Decimal(raw)
    except InvalidOperation:
        return raw  # left for save_product to report
    return int(d) if d == d.to_integral() and "." not in raw else float(d)


def from_cell(attr_type: str, raw: str) -> Any:
    """The attribute value for a cell, in the shape ``save_product`` expects."""
    raw = raw.strip()
    if raw == "":
        return None
    if attr_type == "multi_select":
        return [p.strip() for p in raw.split("|") if p.strip()]
    if attr_type == "boolean":
        low = raw.lower()
        return True if low in TRUE else False if low in FALSE else raw
    if attr_type == "number":
        return _number(raw)
    if attr_type == "measurement":
        value, _, unit = raw.partition(" ")
        return {"value": _number(value), "unit": unit.strip()}
    if attr_type == "range":
        lo, _, hi = raw.partition("..")
        return {"min": _number(lo.strip()), "max": _number(hi.strip())}
    return raw


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------
def _attributes() -> tuple[list[Attribute], list[Attribute]]:
    """(variant attributes, product attributes) in a stable order."""
    attrs = list(Attribute.objects.order_by("position", "code"))
    return [a for a in attrs if a.is_variant], attrs


def header() -> list[str]:
    variant_attrs, attrs = _attributes()
    return (
        BASE_COLUMNS
        + [f"option:{a.code}" for a in variant_attrs]
        + [f"attr:{a.code}" for a in attrs]
    )


def _money(v: Decimal | None) -> str:
    return "" if v is None else f"{v:.2f}"


def export_rows() -> Iterator[list[Any]]:
    """Header, then one row per variant (bundles included, for reference)."""
    variant_attrs, attrs = _attributes()
    cols = header()
    yield cols
    slugs = dict(Category.objects.values_list("id", "slug"))
    products = (
        Product.objects.order_by("name", "id")
        .prefetch_related("variants")
        .only(
            "id",
            "slug",
            "name",
            "type",
            "fulfilment",
            "status",
            "brand",
            "description",
            "primary_category_id",
            "hsn_code",
            "gst_rate",
            "seo_title",
            "seo_description",
            "attributes",
        )
    )
    for p in products.iterator(chunk_size=200):
        product_cells = {
            "handle": p.slug,
            "name": p.name,
            "type": p.type,
            "fulfilment": p.fulfilment,
            "status": p.status,
            "brand": p.brand,
            "description": p.description,
            "category": slugs.get(p.primary_category_id, ""),
            "hsn_code": p.hsn_code,
            "gst_rate": "" if p.gst_rate is None else _num(p.gst_rate),
            "seo_title": p.seo_title,
            "seo_description": p.seo_description,
        }
        for a in attrs:
            product_cells[f"attr:{a.code}"] = to_cell(a.type, (p.attributes or {}).get(a.code))
        for v in p.variants.all():
            cells = {
                **product_cells,
                "sku": v.sku,
                "barcode": v.barcode,
                "price": _money(v.price),
                "compare_at_price": _money(v.compare_at_price),
                "cost": _money(v.cost),
                "weight_grams": "" if v.weight_grams is None else str(v.weight_grams),
                "length_cm": "" if v.length_cm is None else str(v.length_cm),
                "width_cm": "" if v.width_cm is None else str(v.width_cm),
                "height_cm": "" if v.height_cm is None else str(v.height_cm),
                "is_default": "yes" if v.is_default else "no",
                "is_active": "yes" if v.is_active else "no",
            }
            for a in variant_attrs:
                cells[f"option:{a.code}"] = str((v.options or {}).get(a.code, ""))
            yield [safe_cell(cells.get(c, "")) for c in cols]


def write_csv(rows: Iterator[list[Any]] | list[list[Any]]) -> Iterator[str]:
    """CSV text, one line at a time (for streaming responses). Starts with a UTF-8 BOM so
    spreadsheet programs open it with the right encoding."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    yield "﻿"
    for row in rows:
        writer.writerow(row)
        yield buf.getvalue()
        buf.seek(0)
        buf.truncate(0)


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------
@dataclass
class Row:
    number: int  # line in the file (the header is line 1)
    cells: dict[str, str]


@dataclass
class Group:
    handle: str
    rows: list[Row] = field(default_factory=list)


@dataclass
class Outcome:
    handle: str
    rows: list[int]
    name: str
    action: str  # create | update | unchanged | error
    errors: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "handle": self.handle,
            "rows": self.rows,
            "name": self.name,
            "action": self.action,
            "errors": self.errors,
        }


def parse(content: str) -> tuple[list[str], list[Row]]:
    if len(content.encode("utf-8")) > MAX_BYTES:
        raise ImportFileError("The file is larger than 5 MB. Split it into smaller files.")
    content = content.removeprefix("﻿")
    reader = csv.reader(io.StringIO(content))
    try:
        head = [h.strip() for h in next(reader)]
    except StopIteration as exc:
        raise ImportFileError("The file is empty.") from exc
    except csv.Error as exc:
        raise ImportFileError(f"The file is not valid CSV: {exc}.") from exc
    if "sku" not in head:
        raise ImportFileError("The file needs a 'sku' column.")
    if len(set(head)) != len(head):
        raise ImportFileError("Two columns have the same name.")
    known = set(BASE_COLUMNS)
    unknown = [h for h in head if h not in known and not h.startswith(("option:", "attr:"))]
    if unknown:
        raise ImportFileError(f"Unknown column: {unknown[0]}.")
    rows: list[Row] = []
    try:
        for i, values in enumerate(reader, start=2):
            if not any(v.strip() for v in values):
                continue
            if len(rows) >= MAX_ROWS:
                raise ImportFileError(f"The file has more than {MAX_ROWS:,} rows.")
            cells = {
                h: _unquote(values[j].strip()) if j < len(values) else ""
                for j, h in enumerate(head)
            }
            rows.append(Row(i, cells))
    except csv.Error as exc:
        raise ImportFileError(f"The file is not valid CSV: {exc}.") from exc
    if not rows:
        raise ImportFileError("The file has no product rows.")
    return head, rows


def _groups(rows: list[Row]) -> list[Group]:
    groups: dict[str, Group] = {}
    for r in rows:
        handle = (r.cells.get("handle") or r.cells.get("sku") or "").strip().lower()
        groups.setdefault(handle, Group(handle)).rows.append(r)
    return list(groups.values())


def _flag(raw: str) -> bool | None:
    low = raw.strip().lower()
    return True if low in TRUE else False if low in FALSE else None


def document(p: Product) -> dict[str, Any]:
    """The product as a full ``save_product`` document (what the editor would send)."""
    return {
        "name": p.name,
        "slug": p.slug,
        "type": p.type,
        "fulfilment": p.fulfilment,
        "status": p.status,
        "brand": p.brand,
        "description": p.description,
        "primary_category": str(p.primary_category_id) if p.primary_category_id else None,
        "categories": [
            str(link.category_id)
            for link in p.category_links.all()
            if link.category_id != p.primary_category_id
        ],
        "attributes": dict(p.attributes or {}),
        "variant_attributes": list(p.variant_attributes or []),
        "is_downloadable": p.is_downloadable,
        "is_subscription": p.is_subscription,
        "subscription_interval": p.subscription_interval,
        "subscription_interval_count": p.subscription_interval_count,
        "subscription_cycles": p.subscription_cycles,
        "is_customizable": p.is_customizable,
        "is_made_to_order": p.is_made_to_order,
        "lead_time_days": p.lead_time_days,
        "seo_title": p.seo_title,
        "seo_description": p.seo_description,
        "hsn_code": p.hsn_code,
        "gst_rate": None if p.gst_rate is None else str(p.gst_rate),
        "variants": [
            {
                "id": str(v.pk),
                "sku": v.sku,
                "barcode": v.barcode,
                "price": _money(v.price),
                "compare_at_price": _money(v.compare_at_price) or None,
                "cost": _money(v.cost) or None,
                "weight_grams": v.weight_grams,
                "length_cm": v.length_cm,
                "width_cm": v.width_cm,
                "height_cm": v.height_cm,
                "options": dict(v.options or {}),
                "is_default": v.is_default,
                "is_active": v.is_active,
                "track_inventory": v.track_inventory,
                "media": [str(m.asset_id) for m in v.media.all()],
            }
            for v in p.variants.all()
        ],
        "media": [
            {"asset": str(m.asset_id), "alt": m.alt} for m in p.media.all() if m.variant_id is None
        ],
        "bundle_items": [
            {"variant": str(b.variant_id), "quantity": b.quantity} for b in p.bundle_items.all()
        ],
        "customization_fields": [
            {
                "label": c.label,
                "kind": c.kind,
                "is_required": c.is_required,
                "max_length": c.max_length,
            }
            for c in p.customization_fields.all()
        ],
    }


def _canonical(doc: dict[str, Any]) -> str:
    """Comparable form: money and rates as numbers, so "250" equals "250.00"."""

    def norm(v: Any) -> Any:
        if isinstance(v, str):
            try:
                d = Decimal(v)
                if d.is_finite():
                    return f"{d.normalize():f}"
            except InvalidOperation:
                pass
        return v

    out = dict(doc)
    out["gst_rate"] = norm(doc.get("gst_rate"))
    out["variants"] = [
        {k: norm(x) if k in ("price", "compare_at_price", "cost") else x for k, x in v.items()}
        for v in doc.get("variants") or []
    ]
    return json.dumps(out, sort_keys=True, default=str)


class Importer:
    """Checks (dry run) or applies one parsed file."""

    def __init__(self, actor: User, head: list[str], rows: list[Row]) -> None:
        self.actor, self.head, self.rows = actor, set(head), rows
        self.attr_types = dict(Attribute.objects.values_list("code", "type"))
        self.categories = dict(Category.objects.values_list("slug", "id"))
        variants = ProductVariant.objects.values_list("sku", "product_id")
        self.sku_owner = {sku.upper(): pid for sku, pid in variants}
        self.slug_owner = dict(Product.objects.values_list("slug", "id"))
        # The same limits as the editor: products outside the staff member's data scope cannot be
        # changed, and creating needs the create permission.
        from apps.rbac.selectors import has_permission, scope_queryset

        self.editable = set(
            scope_queryset(
                Product.objects.all(), actor, "catalog.product.edit", owner_field="created_by_id"
            ).values_list("id", flat=True)
        )
        self.can_create = has_permission(actor, "catalog.product.create")

    def run(self, *, apply: bool) -> list[Outcome]:
        outcomes: list[Outcome] = []
        seen_skus: dict[str, int] = {}
        for group in _groups(self.rows):
            out = Outcome(group.handle, [r.number for r in group.rows], "", "error")
            outcomes.append(out)
            dup = False
            for r in group.rows:
                sku = r.cells.get("sku", "").upper()
                if sku and sku in seen_skus:
                    out.errors.append(
                        {
                            "row": r.number,
                            "column": "sku",
                            "message": f"SKU repeated (first on row {seen_skus[sku]}).",
                        }
                    )
                    dup = True
                elif sku:
                    seen_skus[sku] = r.number
            if dup:
                continue
            try:
                self._one(group, out, apply=apply)
            except Exception as exc:  # pragma: no cover - reported per product, never fatal
                out.action = "error"
                out.errors.append(
                    {"row": group.rows[0].number, "column": "", "message": f"Unexpected: {exc}"}
                )
        return outcomes

    # -- one product -------------------------------------------------------------------------
    def _one(self, group: Group, out: Outcome, *, apply: bool) -> None:
        first = group.rows[0]
        owners = {self.sku_owner.get(r.cells.get("sku", "").upper()) for r in group.rows} - {None}
        if len(owners) > 1:
            out.errors.append(
                {
                    "row": first.number,
                    "column": "sku",
                    "message": "These SKUs belong to different products. Give them the "
                    "matching handle.",
                }
            )
            return
        product_id = next(iter(owners), None) or self.slug_owner.get(group.handle)
        product = None
        if product_id is not None:
            product = (
                Product.objects.prefetch_related(
                    "variants__media",
                    "media",
                    "bundle_items",
                    "customization_fields",
                    "category_links",
                )
                .filter(pk=product_id)
                .first()
            )
        if product is not None and product.pk not in self.editable:
            out.name = product.name
            out.errors.append(
                {"row": first.number, "column": "", "message": "You cannot edit this product."}
            )
            return
        if product is None and not self.can_create:
            out.errors.append(
                {"row": first.number, "column": "", "message": "You cannot create products."}
            )
            return
        if product is not None and product.type == Product.Type.BUNDLE:
            out.name = product.name
            out.errors.append(
                {
                    "row": first.number,
                    "column": "type",
                    "message": "Bundles cannot be changed by import. Edit them in the editor.",
                }
            )
            return
        before = document(product) if product is not None else None
        doc, variant_rows = self._merge(group, product, before)
        if (doc.get("type") or "") == Product.Type.BUNDLE:
            out.errors.append(
                {
                    "row": first.number,
                    "column": "type",
                    "message": "Bundles cannot be created by import.",
                }
            )
            return
        out.name = str(doc.get("name") or "")
        if doc.pop("_errors", None):
            out.errors.extend(self._pending)
            return
        if before is not None and _canonical(before) == _canonical(doc):
            out.action = "unchanged"
            return
        try:
            with transaction.atomic():
                saved = services.save_product(self.actor, product, doc)
                if not apply:
                    raise _DryRun
        except _DryRun:
            pass
        except services.CatalogError as exc:
            out.errors.extend(self._map_errors(exc, first, variant_rows))
            return
        out.action = "update" if product is not None else "create"
        if apply:
            self.slug_owner[saved.slug] = saved.pk
            for v in saved.variants.all():
                self.sku_owner[v.sku.upper()] = saved.pk

    def _merge(
        self, group: Group, product: Product | None, before: dict[str, Any] | None
    ) -> tuple[dict[str, Any], list[int]]:
        """The new document: the current one with the CSV's columns laid over it."""
        self._pending: list[dict[str, Any]] = []
        first = group.rows[0]
        if "name" in self.head:  # the product's first row with a name, if any
            product_row = next((r for r in group.rows if r.cells.get("name", "").strip()), None)
        else:  # no name column: product columns (if any) come from the first row
            product_row = first
        c = product_row.cells if product_row is not None else {}
        doc: dict[str, Any] = (
            json.loads(json.dumps(before))
            if before is not None
            else {
                "name": "",
                "slug": group.handle if "handle" in self.head and c.get("handle") else "",
                "type": Product.Type.SIMPLE if len(group.rows) == 1 else Product.Type.VARIABLE,
                "fulfilment": Product.Fulfilment.PHYSICAL,
                "status": Product.Status.DRAFT,
                "attributes": {},
                "variant_attributes": [],
                "categories": [],
                "variants": [],
            }
        )

        def err(row: Row, column: str, message: str) -> None:
            self._pending.append({"row": row.number, "column": column, "message": message})

        product_cols = PRODUCT_COLUMNS & self.head if product_row is not None else set()
        attr_cols = [h for h in self.head if h.startswith("attr:")] if product_row else []
        if product_row is None and product is None:
            err(first, "name", "A new product needs a name.")
        anchor = product_row or first
        for col in product_cols:
            raw = c.get(col, "")
            if col == "category":
                if raw == "":
                    doc["primary_category"] = None
                elif raw.lower() in self.categories:
                    doc["primary_category"] = str(self.categories[raw.lower()])
                    doc["categories"] = [
                        x for x in doc.get("categories", []) if x != doc["primary_category"]
                    ]
                else:
                    err(anchor, "category", f"No category with the address '{raw}'.")
            elif col == "gst_rate":
                doc["gst_rate"] = raw or None
            elif col in ("type", "fulfilment", "status"):
                if raw:
                    doc[col] = raw.lower()
            else:
                doc[col] = raw
        for col in attr_cols:
            if col.startswith("attr:"):
                code = col[5:]
                if code not in self.attr_types:
                    err(anchor, col, f"No attribute with the code '{code}'.")
                    continue
                value = from_cell(self.attr_types[code], c.get(col, ""))
                if value is None:
                    doc["attributes"].pop(code, None)
                else:
                    doc["attributes"][code] = value

        option_cols = [h for h in self.head if h.startswith("option:")]
        if product is None and doc["type"] == Product.Type.VARIABLE:
            used = [
                h[7:] for h in option_cols if any(r.cells.get(h, "").strip() for r in group.rows)
            ]
            doc["variant_attributes"] = used

        by_sku = {v["sku"].upper(): v for v in doc["variants"]}
        variant_rows: list[int] = [first.number] * len(doc["variants"])
        for r in group.rows:
            sku = r.cells.get("sku", "").strip()
            if not sku:
                err(r, "sku", "Required.")
                continue
            v = by_sku.get(sku.upper())
            if v is None:
                v = {"sku": sku, "options": {}, "is_active": True, "track_inventory": True}
                doc["variants"].append(v)
                variant_rows.append(r.number)
                by_sku[sku.upper()] = v
            else:
                variant_rows[doc["variants"].index(v)] = r.number
            for col in VARIANT_COLUMNS & self.head:
                raw = r.cells.get(col, "")
                if col in ("is_default", "is_active"):
                    flag = _flag(raw)
                    if flag is None:
                        err(r, col, "Use yes or no.")
                    elif raw.strip() or col == "is_default":
                        v[col] = flag
                elif col == "weight_grams":
                    if raw == "":
                        v[col] = None
                    elif raw.isdigit():
                        v[col] = int(raw)
                    else:
                        err(r, col, "Weight in whole grams.")
                elif col in ("length_cm", "width_cm", "height_cm"):
                    if raw == "":
                        v[col] = None
                    elif raw.isdigit():
                        v[col] = int(raw)
                    else:
                        err(r, col, "Size in whole centimetres.")
                elif col in ("compare_at_price", "cost"):
                    v[col] = raw or None
                elif col != "sku":
                    v[col] = raw
            for col in option_cols:
                code = col[7:]
                raw = r.cells.get(col, "").strip()
                if raw:
                    v["options"][code] = raw
                elif code in v["options"] and code not in doc.get("variant_attributes", []):
                    v["options"].pop(code)
        defaults = [v for v in doc["variants"] if v.get("is_default")]
        if not defaults and doc["variants"]:
            doc["variants"][0]["is_default"] = True
        elif len(defaults) > 1:
            err(first, "is_default", "Only one variant of a product can be the default.")
        if self._pending:
            doc["_errors"] = True
        return doc, variant_rows

    def _map_errors(
        self, exc: services.CatalogError, first: Row, variant_rows: list[int]
    ) -> list[dict[str, Any]]:
        if not exc.fields:
            return [{"row": first.number, "column": "", "message": exc.detail}]
        out = []
        for key, message in exc.fields.items():
            row, column = first.number, key
            if key.startswith("variants["):
                idx_text, _, rest = key[len("variants[") :].partition("]")
                rest = rest.lstrip(".")
                if idx_text.isdigit() and int(idx_text) < len(variant_rows):
                    row = variant_rows[int(idx_text)]
                column = f"option:{rest.split('.', 1)[1]}" if rest.startswith("options.") else rest
            elif key.startswith("attributes."):
                column = f"attr:{key.split('.', 1)[1]}"
            elif key == "primary_category":
                column = "category"
            elif key == "variants":
                column = "sku"
            elif key not in BASE_COLUMNS:
                message = f"{key}: {message}"
                column = ""
            out.append({"row": row, "column": column, "message": message})
        return out


class _DryRun(Exception):
    """Raised inside the savepoint to roll a dry-run save back."""


def summarise(outcomes: list[Outcome]) -> dict[str, int]:
    counts = {"create": 0, "update": 0, "unchanged": 0, "error": 0}
    for o in outcomes:
        counts[o.action] += 1
    return counts


def error_rows(results: list[dict[str, Any]]) -> list[list[Any]]:
    rows: list[list[Any]] = [["row", "handle", "column", "message"]]
    for r in results:
        for e in r.get("errors", []):
            rows.append([e["row"], safe_cell(r["handle"]), e["column"], safe_cell(e["message"])])
    return rows
