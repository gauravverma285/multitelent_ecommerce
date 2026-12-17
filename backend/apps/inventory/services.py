"""Inventory business rules.

Every stock change goes through ``_apply`` on a row-locked ``StockLevel`` and writes one
``StockMovement`` in the same transaction. Rows are locked in a deterministic order (by id), so
concurrent operations serialise instead of deadlocking, and DB CHECK constraints are the last
line of defence against negative stock or over-reservation.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone
from django.utils.text import slugify

from apps.accounts.models import User
from apps.audit import services as audit
from apps.catalog.attributes import AttributeValueError, clean_text
from apps.catalog.models import ProductVariant
from apps.inventory.models import (
    Batch,
    DocumentCounter,
    GoodsReceipt,
    GoodsReceiptLine,
    InventoryItem,
    Location,
    PurchaseOrder,
    PurchaseOrderLine,
    ReorderRule,
    Reservation,
    StockCount,
    StockCountLine,
    StockLevel,
    StockMovement,
    StockSettings,
    Supplier,
    SupplierItem,
    Transfer,
    TransferLine,
)
from core.tenant_context import require_tenant_id

MAX_QUANTITY = 1_000_000
MAX_LINES = 200
ADJUST_REASONS = {"correction", "loss", "found", "theft", "return", "other"}
MAX_COST = Decimal("9999999999.99")


class InventoryError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def _invalid(fields: dict[str, str], detail: str = "Please fix the highlighted fields.") -> None:
    if fields:
        raise InventoryError("invalid", detail, 400, fields)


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


def _qty(
    value: Any,
    field: str,
    errors: dict[str, str],
    *,
    allow_zero: bool = False,
    allow_negative: bool = False,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        errors[field] = "Must be a whole number."
        return 0
    lo = -MAX_QUANTITY if allow_negative else (0 if allow_zero else 1)
    if not lo <= value <= MAX_QUANTITY or (value == 0 and not allow_zero):
        errors[field] = "Out of range." if value else "Must not be zero."
        return 0
    return value


def _cost(value: Any, field: str, errors: dict[str, str]) -> Decimal:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, TypeError):
        errors[field] = "Must be an amount."
        return Decimal("0")
    if not d.is_finite() or d < 0 or d > MAX_COST or d != d.quantize(Decimal("0.01")):
        errors[field] = "Use a positive amount with at most 2 decimals."
        return Decimal("0")
    return d


def _date(value: Any, field: str, errors: dict[str, str]) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        errors[field] = "Use a date like 2026-01-31."
        return None


def settings_for_tenant() -> StockSettings:
    """The tenant's settings row, created race-free on first use (concurrent checkouts)."""
    obj = StockSettings.objects.first()
    if obj is None:
        StockSettings.objects.bulk_create(
            [StockSettings(tenant_id=require_tenant_id())], ignore_conflicts=True
        )
        obj = StockSettings.objects.get()
    return obj


def item_for(variant: ProductVariant, *, lock: bool = False) -> InventoryItem:
    qs = InventoryItem.objects.filter(variant=variant)
    item = (qs.select_for_update() if lock else qs).first()
    if item is None:
        InventoryItem.objects.bulk_create(
            [InventoryItem(variant=variant, tenant_id=variant.tenant_id)], ignore_conflicts=True
        )
        item = (qs.select_for_update() if lock else qs).get()
    return item


def next_number(prefix: str) -> str:
    """Gap-free per-tenant document numbers (the counter row is locked)."""
    DocumentCounter.objects.bulk_create(
        [DocumentCounter(prefix=prefix, tenant_id=require_tenant_id())], ignore_conflicts=True
    )
    counter = DocumentCounter.objects.select_for_update().get(prefix=prefix)
    counter.value += 1
    counter.save(update_fields=["value", "updated_at"])
    return f"{prefix}-{counter.value:04d}"


# ---------------------------------------------------------------------------
# Ledger core
# ---------------------------------------------------------------------------
Key = tuple[Any, Any, Any]  # (variant_id, location_id, batch_id | None)


def _lock_levels(keys: list[Key]) -> dict[Key, StockLevel]:
    """Create missing balance rows, then lock all of them in id order (deadlock-free)."""
    keys = list(dict.fromkeys(keys))
    tenant_id = require_tenant_id()
    StockLevel.objects.bulk_create(
        [
            StockLevel(variant_id=v, location_id=loc, batch_id=b, tenant_id=tenant_id)
            for v, loc, b in keys
        ],
        ignore_conflicts=True,
    )
    cond = Q(pk__in=[])
    for v, loc, b in keys:
        cond |= (
            Q(variant_id=v, location_id=loc, batch_id=b)
            if b
            else Q(variant_id=v, location_id=loc, batch__isnull=True)
        )
    levels = StockLevel.objects.select_for_update().filter(cond).order_by("id")
    return {(lv.variant_id, lv.location_id, lv.batch_id): lv for lv in levels}


def _apply(
    level: StockLevel,
    kind: str,
    *,
    on_hand: int = 0,
    reserved: int = 0,
    damaged: int = 0,
    actor: User | None = None,
    reason: str = "",
    note: str = "",
    reference: str = "",
    unit_cost: Decimal | None = None,
) -> StockMovement:
    new_on_hand = level.on_hand + on_hand
    new_reserved = level.reserved + reserved
    new_damaged = level.damaged + damaged
    if new_on_hand < 0 or new_damaged < 0 or new_reserved < 0 or new_reserved > new_on_hand:
        raise InventoryError(
            "insufficient_stock",
            f"Not enough stock: {level.on_hand - level.reserved} available "
            f"({level.reserved} reserved, {level.damaged} damaged).",
            409,
        )
    level.on_hand, level.reserved, level.damaged = new_on_hand, new_reserved, new_damaged
    try:
        with transaction.atomic():
            level.save(update_fields=["on_hand", "reserved", "damaged", "updated_at"])
    except IntegrityError as exc:  # CHECK constraints: the last line of defence
        raise InventoryError("insufficient_stock", "Not enough stock.", 409) from exc
    if on_hand - reserved < 0:
        from apps.webhooks.events import on_stock_change

        on_stock_change(level.variant_id, level.location_id, on_hand - reserved)
    return StockMovement.objects.create(
        variant_id=level.variant_id,
        location_id=level.location_id,
        batch_id=level.batch_id,
        kind=kind,
        on_hand_change=on_hand,
        reserved_change=reserved,
        damaged_change=damaged,
        on_hand_after=new_on_hand,
        unit_cost=unit_cost,
        reason=reason,
        note=note[:300],
        reference=reference,
        created_by_id=actor.pk if actor else None,
    )


def _variant(value: Any, field: str, errors: dict[str, str]) -> ProductVariant | None:
    v = (
        ProductVariant.objects.select_related("product").filter(pk=value or None).first()
        if _is_uuid(value)
        else None
    )
    if v is None:
        errors[field] = "Product variant not found."
    return v


def _location(
    value: Any, field: str, errors: dict[str, str], *, active: bool = True
) -> Location | None:
    loc = Location.objects.filter(pk=value).first() if _is_uuid(value) else None
    if loc is None:
        errors[field] = "Location not found."
    elif active and not loc.is_active:
        errors[field] = "This location is inactive."
    return loc


def _is_uuid(value: Any) -> bool:
    import uuid

    try:
        uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return False
    return True


def _resolve_batch(
    variant: ProductVariant,
    data: dict[str, Any],
    field: str,
    errors: dict[str, str],
    *,
    create: bool,
) -> Batch | None:
    """Tracked variants need a batch (existing id, or a new number when ``create``)."""
    item = item_for(variant)
    batch_id, number = data.get("batch"), (data.get("batch_number") or "").strip()
    if not item.track_batches:
        if batch_id or number:
            errors[field] = "This product does not track batches."
        return None
    if batch_id:
        b = (
            Batch.objects.filter(pk=batch_id, variant=variant).first()
            if _is_uuid(batch_id)
            else None
        )
        if b is None:
            errors[field] = "Batch not found."
        return b
    if number and create:
        expires = _date(data.get("expires_on"), f"{field}.expires_on", errors)
        made = _date(data.get("manufactured_on"), f"{field}.manufactured_on", errors)
        if len(number) > 60:
            errors[field] = "At most 60 characters."
            return None
        if expires and made and expires < made:
            errors[f"{field}.expires_on"] = "Expiry must be after manufacture."
            return None
        existing = Batch.objects.filter(variant=variant, number=number).first()
        if existing:
            return existing
        if errors:
            return None
        return Batch.objects.create(
            variant=variant, number=number, expires_on=expires, manufactured_on=made
        )
    errors[field] = "Choose a batch." if not create else "Give a batch number."
    return None


# ---------------------------------------------------------------------------
# Locations & settings
# ---------------------------------------------------------------------------
LOCATION_TEXT = {
    "name": 120,
    "address_line1": 200,
    "address_line2": 200,
    "city": 100,
    "state": 100,
    "postal_code": 20,
    "phone": 30,
}


@transaction.atomic
def save_location(actor: User, loc: Location | None, data: dict[str, Any]) -> Location:
    errors: dict[str, str] = {}
    fields: dict[str, Any] = {}
    for f, n in LOCATION_TEXT.items():
        if f in data or (loc is None and f == "name"):
            fields[f] = _text(data.get(f), f, errors, max_length=n, required=f == "name")
    if loc is None or "code" in data:
        code = slugify(data.get("code") or data.get("name") or "")[:40]
        if not code:
            errors["code"] = "Use letters or numbers."
        fields["code"] = code
    if "country" in data:
        c = (data["country"] or "").upper()
        if c and (len(c) != 2 or not c.isalpha()):
            errors["country"] = "Use a 2-letter country code."
        fields["country"] = c
    if "type" in data:
        if data["type"] not in (Location.Type.WAREHOUSE, Location.Type.STORE):
            errors["type"] = "Choose warehouse or store."
        fields["type"] = data["type"]
    for f in ("is_active", "fulfils_online", "is_default"):
        if f in data:
            fields[f] = bool(data[f])
    _invalid(errors)
    if "code" in fields:
        qs = Location.objects.filter(code=fields["code"])
        if loc is not None:
            qs = qs.exclude(pk=loc.pk)
        if qs.exists():
            raise InventoryError(
                "code_taken", "Another location uses this code.", 409, {"code": "Already used."}
            )
    first = not Location.objects.exists()
    if fields.get("is_default") or first:
        fields["is_default"] = True
        fields["is_active"] = True
        Location.objects.filter(is_default=True).exclude(pk=loc.pk if loc else None).update(
            is_default=False
        )
    if loc is not None and loc.is_default and fields.get("is_active") is False:
        raise InventoryError("default_location", "The default location cannot be deactivated.", 409)
    if loc is not None and loc.is_default and fields.get("is_default") is False:
        raise InventoryError("default_location", "Make another location the default instead.", 409)
    if loc is None:
        loc = Location.objects.create(**fields)
        action = "inventory.location_created"
    else:
        for k, v in fields.items():
            setattr(loc, k, v)
        loc.save()
        action = "inventory.location_updated"
    audit.record(action, actor=actor, target=loc, changes={"code": loc.code})
    return loc


@transaction.atomic
def delete_location(actor: User, loc: Location) -> None:
    if (
        StockMovement.objects.filter(location=loc).exists()
        or PurchaseOrder.objects.filter(location=loc).exists()
    ):
        raise InventoryError(
            "in_use", "This location has stock history. Deactivate it instead.", 409
        )
    if loc.is_default:
        raise InventoryError("default_location", "The default location cannot be deleted.", 409)
    audit.record("inventory.location_deleted", actor=actor, target=loc, changes={"code": loc.code})
    StockLevel.objects.filter(location=loc).delete()
    ReorderRule.objects.filter(location=loc).delete()
    loc.delete()


@transaction.atomic
def update_settings(actor: User, data: dict[str, Any]) -> StockSettings:
    s = settings_for_tenant()
    errors: dict[str, str] = {}
    if "show_quantities" in data:
        s.show_quantities = bool(data["show_quantities"])
    if "low_stock_threshold" in data:
        s.low_stock_threshold = _qty(
            data["low_stock_threshold"], "low_stock_threshold", errors, allow_zero=True
        )
    if "reservation_minutes" in data:
        m = _qty(data["reservation_minutes"], "reservation_minutes", errors)
        if m and not 1 <= m <= 1440:
            errors["reservation_minutes"] = "Between 1 and 1440 minutes."
        s.reservation_minutes = m
    _invalid(errors)
    s.save()
    audit.record("inventory.settings_updated", actor=actor, target=s)
    return s


@transaction.atomic
def configure_variant(actor: User, variant: ProductVariant, data: dict[str, Any]) -> InventoryItem:
    """Batch tracking (only while the variant has no stock) and per-location reorder rules."""
    item = item_for(variant, lock=True)
    errors: dict[str, str] = {}
    if "track_batches" in data and bool(data["track_batches"]) != item.track_batches:
        if StockMovement.objects.filter(variant=variant).exists():
            raise InventoryError(
                "has_stock", "Batch tracking can only change before the product has stock.", 409
            )
        item.track_batches = bool(data["track_batches"])
        item.save(update_fields=["track_batches", "updated_at"])
    if "reorder_rules" in data:
        rules = data["reorder_rules"]
        if not isinstance(rules, list) or len(rules) > 100:
            errors["reorder_rules"] = "Invalid rules."
            rules = []
        clean: list[tuple[Location, int, int]] = []
        for i, r in enumerate(rules):
            r = r if isinstance(r, dict) else {}
            loc = _location(r.get("location"), f"reorder_rules[{i}].location", errors, active=False)
            point = _qty(
                r.get("reorder_point"), f"reorder_rules[{i}].reorder_point", errors, allow_zero=True
            )
            quantity = _qty(
                r.get("reorder_quantity", 0),
                f"reorder_rules[{i}].reorder_quantity",
                errors,
                allow_zero=True,
            )
            if loc:
                clean.append((loc, point, quantity))
        if len({c[0].pk for c in clean}) != len(clean):
            errors["reorder_rules"] = "One rule per location."
        _invalid(errors)
        ReorderRule.objects.filter(variant=variant).delete()
        ReorderRule.objects.bulk_create(
            ReorderRule(
                variant=variant,
                location=loc,
                reorder_point=p,
                reorder_quantity=q,
                tenant_id=variant.tenant_id,
            )
            for loc, p, q in clean
        )
    _invalid(errors)
    audit.record(
        "inventory.variant_configured",
        actor=actor,
        target=variant,
        changes={"track_batches": item.track_batches},
    )
    return item


# ---------------------------------------------------------------------------
# Manual operations
# ---------------------------------------------------------------------------
def _not_frozen(location_id: Any, variant_ids: list[Any]) -> None:
    from apps.inventory.count_sheets import check_not_frozen

    check_not_frozen(location_id, variant_ids)


def _common(
    data: dict[str, Any], errors: dict[str, str], *, create_batch: bool
) -> tuple[ProductVariant | None, Location | None, Batch | None]:
    variant = _variant(data.get("variant"), "variant", errors)
    loc = _location(data.get("location"), "location", errors)
    batch = _resolve_batch(variant, data, "batch", errors, create=create_batch) if variant else None
    if variant is not None and not variant.track_inventory:
        errors["variant"] = "This product does not track inventory."
    return variant, loc, batch


@transaction.atomic
def adjust(actor: User, data: dict[str, Any]) -> StockMovement:
    errors: dict[str, str] = {}
    change = _qty(data.get("quantity_change"), "quantity_change", errors, allow_negative=True)
    reason = data.get("reason") or ""
    if reason not in ADJUST_REASONS:
        errors["reason"] = "Choose a reason."
    note = _text(data.get("note"), "note", errors, max_length=300)
    variant, loc, batch = _common(data, errors, create_batch=change > 0)
    _invalid(errors)
    assert variant and loc
    _not_frozen(loc.pk, [variant.pk])
    level = _lock_levels([(variant.pk, loc.pk, batch.pk if batch else None)])
    lv = next(iter(level.values()))
    if change < 0 and lv.on_hand - lv.reserved < -change:
        raise InventoryError(
            "insufficient_stock",
            f"Only {lv.on_hand - lv.reserved} can be removed "
            f"({lv.reserved} are reserved for orders).",
            409,
        )
    mv = _apply(
        lv, StockMovement.Kind.ADJUSTMENT, on_hand=change, actor=actor, reason=reason, note=note
    )
    audit.record(
        "inventory.stock_adjusted",
        actor=actor,
        target=variant,
        changes={"location": loc.code, "change": change, "reason": reason},
    )
    return mv


@transaction.atomic
def mark_damaged(actor: User, data: dict[str, Any]) -> StockMovement:
    errors: dict[str, str] = {}
    qty = _qty(data.get("quantity"), "quantity", errors)
    note = _text(data.get("note"), "note", errors, max_length=300)
    variant, loc, batch = _common(data, errors, create_batch=False)
    _invalid(errors)
    assert variant and loc
    _not_frozen(loc.pk, [variant.pk])
    lv = next(iter(_lock_levels([(variant.pk, loc.pk, batch.pk if batch else None)]).values()))
    if lv.on_hand - lv.reserved < qty:
        raise InventoryError(
            "insufficient_stock", f"Only {lv.on_hand - lv.reserved} available.", 409
        )
    mv = _apply(lv, StockMovement.Kind.DAMAGE, on_hand=-qty, damaged=qty, actor=actor, note=note)
    audit.record(
        "inventory.stock_damaged",
        actor=actor,
        target=variant,
        changes={"location": loc.code, "quantity": qty},
    )
    return mv


@transaction.atomic
def write_off(actor: User, data: dict[str, Any]) -> StockMovement:
    errors: dict[str, str] = {}
    qty = _qty(data.get("quantity"), "quantity", errors)
    note = _text(data.get("note"), "note", errors, max_length=300)
    variant, loc, batch = _common(data, errors, create_batch=False)
    _invalid(errors)
    assert variant and loc
    _not_frozen(loc.pk, [variant.pk])
    lv = next(iter(_lock_levels([(variant.pk, loc.pk, batch.pk if batch else None)]).values()))
    mv = _apply(lv, StockMovement.Kind.WRITE_OFF, damaged=-qty, actor=actor, note=note)
    audit.record(
        "inventory.damaged_written_off",
        actor=actor,
        target=variant,
        changes={"location": loc.code, "quantity": qty},
    )
    return mv


@transaction.atomic
def record_count(actor: User, data: dict[str, Any]) -> StockCount:
    """Set on-hand to what was counted; differences become ``count`` movements."""
    errors: dict[str, str] = {}
    loc = _location(data.get("location"), "location", errors)
    note = _text(data.get("note"), "note", errors, max_length=300)
    raw = data.get("lines")
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_LINES:
        errors["lines"] = f"Count 1 to {MAX_LINES} items."
        raw = []
    lines: list[tuple[ProductVariant, Batch | None, int]] = []
    for i, r in enumerate(raw):
        r = r if isinstance(r, dict) else {}
        v = _variant(r.get("variant"), f"lines[{i}].variant", errors)
        b = _resolve_batch(v, r, f"lines[{i}].batch", errors, create=True) if v else None
        counted = _qty(r.get("counted"), f"lines[{i}].counted", errors, allow_zero=True)
        if v is not None:
            lines.append((v, b, counted))
    keys = [(v.pk, loc.pk if loc else None, b.pk if b else None) for v, b, _ in lines]
    if len(set(keys)) != len(keys):
        errors["lines"] = "Each item can be counted once."
    _invalid(errors)
    assert loc
    _not_frozen(loc.pk, [v.pk for v, _, _ in lines])
    levels = _lock_levels(keys)
    count = StockCount.objects.create(
        number=next_number("SC"), location=loc, note=note, created_by_id=actor.pk
    )
    for (v, b, counted), key in zip(lines, keys, strict=True):
        lv = levels[key]
        if counted < lv.reserved:
            raise InventoryError(
                "below_reserved",
                f"{v.sku}: counted {counted} but {lv.reserved} are reserved for orders.",
                409,
            )
        StockCountLine.objects.create(
            count=count, variant=v, batch=b, expected=lv.on_hand, counted=counted
        )
        if counted != lv.on_hand:
            _apply(
                lv,
                StockMovement.Kind.COUNT,
                on_hand=counted - lv.on_hand,
                actor=actor,
                reference=count.number,
                note=note,
            )
    audit.record(
        "inventory.stock_counted",
        actor=actor,
        target=count,
        changes={"location": loc.code, "lines": len(lines)},
    )
    return count


# ---------------------------------------------------------------------------
# Transfers
# ---------------------------------------------------------------------------
@transaction.atomic
def create_transfer(actor: User, data: dict[str, Any]) -> Transfer:
    errors: dict[str, str] = {}
    src = _location(data.get("from_location"), "from_location", errors)
    dst = _location(data.get("to_location"), "to_location", errors)
    if src and dst and src.pk == dst.pk:
        errors["to_location"] = "Choose a different location."
    note = _text(data.get("note"), "note", errors, max_length=300)
    raw = data.get("lines")
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_LINES:
        errors["lines"] = f"Add 1 to {MAX_LINES} items."
        raw = []
    lines = []
    for i, r in enumerate(raw):
        r = r if isinstance(r, dict) else {}
        v = _variant(r.get("variant"), f"lines[{i}].variant", errors)
        b = _resolve_batch(v, r, f"lines[{i}].batch", errors, create=False) if v else None
        q = _qty(r.get("quantity"), f"lines[{i}].quantity", errors)
        if v is not None and not v.track_inventory:
            errors[f"lines[{i}].variant"] = "This product does not track inventory."
        lines.append((v, b, q))
    _invalid(errors)
    t = Transfer.objects.create(
        number=next_number("TR"),
        from_location=src,
        to_location=dst,
        note=note,
        created_by_id=actor.pk,
    )
    TransferLine.objects.bulk_create(
        TransferLine(transfer=t, variant=v, batch=b, quantity=q, tenant_id=t.tenant_id)
        for v, b, q in lines
    )
    audit.record("inventory.transfer_created", actor=actor, target=t, changes={"number": t.number})
    return t


@transaction.atomic
def dispatch_transfer(actor: User, transfer: Transfer) -> Transfer:
    t = Transfer.objects.select_for_update().get(pk=transfer.pk)
    if t.status != Transfer.Status.DRAFT:
        raise InventoryError("bad_status", "Only draft transfers can be dispatched.", 409)
    lines = list(t.lines.all())
    _not_frozen(t.from_location_id, [ln.variant_id for ln in lines])
    levels = _lock_levels([(ln.variant_id, t.from_location_id, ln.batch_id) for ln in lines])
    for ln in lines:
        lv = levels[(ln.variant_id, t.from_location_id, ln.batch_id)]
        if lv.on_hand - lv.reserved < ln.quantity:
            raise InventoryError(
                "insufficient_stock",
                f"{ln.variant.sku}: only {lv.on_hand - lv.reserved} available at the source.",
                409,
            )
        _apply(
            lv,
            StockMovement.Kind.TRANSFER_OUT,
            on_hand=-ln.quantity,
            actor=actor,
            reference=t.number,
        )
    t.status, t.dispatched_at = Transfer.Status.IN_TRANSIT, timezone.now()
    t.save(update_fields=["status", "dispatched_at", "updated_at"])
    audit.record(
        "inventory.transfer_dispatched", actor=actor, target=t, changes={"number": t.number}
    )
    return t


@transaction.atomic
def receive_transfer(
    actor: User, transfer: Transfer, quantities: dict[str, int] | None
) -> Transfer:
    """Receive all (``quantities`` None) or part of an in-transit transfer."""
    t = Transfer.objects.select_for_update().get(pk=transfer.pk)
    if t.status != Transfer.Status.IN_TRANSIT:
        raise InventoryError("bad_status", "Only transfers in transit can be received.", 409)
    lines = {str(ln.pk): ln for ln in t.lines.select_for_update()}
    todo: dict[str, int] = (
        {k: ln.quantity - ln.received_quantity for k, ln in lines.items()}
        if quantities is None
        else quantities
    )
    errors: dict[str, str] = {}
    for k, q in todo.items():
        ln = lines.get(str(k))
        if ln is None:
            errors[f"lines.{k}"] = "Not a line of this transfer."
        elif not isinstance(q, int) or q < 0 or q > ln.quantity - ln.received_quantity:
            errors[f"lines.{k}"] = f"Between 0 and {ln.quantity - ln.received_quantity}."
    _invalid(errors)
    keys = [
        (lines[k].variant_id, t.to_location_id, lines[k].batch_id) for k, q in todo.items() if q
    ]
    _not_frozen(t.to_location_id, [k[0] for k in keys])
    levels = _lock_levels(keys)
    for k, q in todo.items():
        if not q:
            continue
        ln = lines[k]
        _apply(
            levels[(ln.variant_id, t.to_location_id, ln.batch_id)],
            StockMovement.Kind.TRANSFER_IN,
            on_hand=q,
            actor=actor,
            reference=t.number,
        )
        ln.received_quantity += q
        ln.save(update_fields=["received_quantity", "updated_at"])
    if all(ln.received_quantity == ln.quantity for ln in lines.values()):
        t.status = Transfer.Status.RECEIVED
        t.save(update_fields=["status", "updated_at"])
    audit.record(
        "inventory.transfer_received",
        actor=actor,
        target=t,
        changes={"number": t.number, "status": t.status},
    )
    return t


@transaction.atomic
def cancel_transfer(actor: User, transfer: Transfer) -> Transfer:
    """Draft: just cancel. In transit: whatever was not received goes back to the source."""
    t = Transfer.objects.select_for_update().get(pk=transfer.pk)
    if t.status not in (Transfer.Status.DRAFT, Transfer.Status.IN_TRANSIT):
        raise InventoryError("bad_status", "This transfer can no longer be cancelled.", 409)
    if t.status == Transfer.Status.IN_TRANSIT:
        lines = [ln for ln in t.lines.all() if ln.quantity > ln.received_quantity]
        _not_frozen(t.from_location_id, [ln.variant_id for ln in lines])
        levels = _lock_levels([(ln.variant_id, t.from_location_id, ln.batch_id) for ln in lines])
        for ln in lines:
            _apply(
                levels[(ln.variant_id, t.from_location_id, ln.batch_id)],
                StockMovement.Kind.TRANSFER_IN,
                on_hand=ln.quantity - ln.received_quantity,
                actor=actor,
                reference=t.number,
                reason="returned",
            )
    t.status = Transfer.Status.CANCELLED
    t.save(update_fields=["status", "updated_at"])
    audit.record(
        "inventory.transfer_cancelled", actor=actor, target=t, changes={"number": t.number}
    )
    return t


# ---------------------------------------------------------------------------
# Suppliers & purchase orders
# ---------------------------------------------------------------------------
SUPPLIER_TEXT = {"name": 150, "contact_name": 120, "phone": 30, "tax_id": 40, "payment_terms": 100}


@transaction.atomic
def save_supplier(actor: User, supplier: Supplier | None, data: dict[str, Any]) -> Supplier:
    errors: dict[str, str] = {}
    fields: dict[str, Any] = {}
    for f, n in SUPPLIER_TEXT.items():
        if f in data or (supplier is None and f == "name"):
            fields[f] = _text(data.get(f), f, errors, max_length=n, required=f == "name")
    for f, n in (("address", 1000), ("notes", 2000)):
        if f in data:
            fields[f] = _text(data[f], f, errors, max_length=n, multiline=True)
    if supplier is None or "code" in data:
        fields["code"] = slugify(data.get("code") or data.get("name") or "")[:40]
        if not fields["code"]:
            errors["code"] = "Use letters or numbers."
    if "email" in data:
        email = (data["email"] or "").strip()
        if email and ("@" not in email or len(email) > 254 or " " in email):
            errors["email"] = "Enter a valid email address."
        fields["email"] = email
    if "currency" in data:
        cur = (data["currency"] or "").upper()
        if len(cur) != 3 or not cur.isalpha():
            errors["currency"] = "Use a 3-letter currency code."
        fields["currency"] = cur
    if "lead_time_days" in data:
        lt = data["lead_time_days"]
        if lt in (None, ""):
            fields["lead_time_days"] = None
        elif not isinstance(lt, int) or not 0 <= lt <= 365:
            errors["lead_time_days"] = "Between 0 and 365 days."
        else:
            fields["lead_time_days"] = lt
    if "is_active" in data:
        fields["is_active"] = bool(data["is_active"])
    _invalid(errors)
    if "code" in fields:
        qs = Supplier.objects.filter(code=fields["code"])
        if supplier is not None:
            qs = qs.exclude(pk=supplier.pk)
        if qs.exists():
            raise InventoryError(
                "code_taken", "Another supplier uses this code.", 409, {"code": "Already used."}
            )
    if supplier is None:
        supplier = Supplier.objects.create(**fields)
    else:
        for k, v in fields.items():
            setattr(supplier, k, v)
        supplier.save()
    if "items" in data:
        _replace_supplier_items(supplier, data["items"])
    audit.record(
        "inventory.supplier_saved", actor=actor, target=supplier, changes={"code": supplier.code}
    )
    return supplier


def _replace_supplier_items(supplier: Supplier, raw: Any) -> None:
    errors: dict[str, str] = {}
    if not isinstance(raw, list) or len(raw) > 1000:
        raise InventoryError("invalid", "Invalid items.", 400, {"items": "Invalid items."})
    rows = []
    for i, r in enumerate(raw):
        r = r if isinstance(r, dict) else {}
        v = _variant(r.get("variant"), f"items[{i}].variant", errors)
        cost = (
            None
            if r.get("unit_cost") in (None, "")
            else _cost(r["unit_cost"], f"items[{i}].unit_cost", errors)
        )
        moq = _qty(r.get("min_order_quantity", 1), f"items[{i}].min_order_quantity", errors)
        sku = _text(r.get("supplier_sku"), f"items[{i}].supplier_sku", errors, max_length=64)
        if v:
            rows.append(
                SupplierItem(
                    supplier=supplier,
                    variant=v,
                    unit_cost=cost,
                    min_order_quantity=moq,
                    supplier_sku=sku,
                    tenant_id=supplier.tenant_id,
                )
            )
    if len({r.variant_id for r in rows}) != len(rows):
        errors["items"] = "Each product once."
    _invalid(errors)
    SupplierItem.objects.filter(supplier=supplier).delete()
    SupplierItem.objects.bulk_create(rows)


def _po_lines(raw: Any, errors: dict[str, str]) -> list[tuple[ProductVariant, int, Decimal]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_LINES:
        errors["lines"] = f"Add 1 to {MAX_LINES} items."
        return []
    out = []
    for i, r in enumerate(raw):
        r = r if isinstance(r, dict) else {}
        v = _variant(r.get("variant"), f"lines[{i}].variant", errors)
        q = _qty(r.get("quantity"), f"lines[{i}].quantity", errors)
        c = _cost(r.get("unit_cost"), f"lines[{i}].unit_cost", errors)
        if v is not None and not v.track_inventory:
            errors[f"lines[{i}].variant"] = "This product does not track inventory."
        if v:
            out.append((v, q, c))
    if len({v.pk for v, _, _ in out}) != len(out):
        errors["lines"] = "Each product once per order."
    return out


@transaction.atomic
def save_purchase_order(
    actor: User, po: PurchaseOrder | None, data: dict[str, Any]
) -> PurchaseOrder:
    if po is not None:
        po = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
        if po.status != PurchaseOrder.Status.DRAFT:
            raise InventoryError("bad_status", "Only draft purchase orders can be edited.", 409)
    errors: dict[str, str] = {}
    supplier = (
        Supplier.objects.filter(pk=data.get("supplier")).first()
        if _is_uuid(data.get("supplier"))
        else None
    )
    if supplier is None:
        errors["supplier"] = "Supplier not found."
    loc = _location(data.get("location"), "location", errors)
    expected = _date(data.get("expected_on"), "expected_on", errors)
    notes = _text(data.get("notes"), "notes", errors, max_length=2000, multiline=True)
    lines = _po_lines(data.get("lines"), errors)
    _invalid(errors)
    assert supplier and loc
    if po is None:
        po = PurchaseOrder.objects.create(
            number=next_number("PO"),
            supplier=supplier,
            location=loc,
            expected_on=expected,
            notes=notes,
            currency=supplier.currency,
            created_by_id=actor.pk,
        )
    else:
        po.supplier, po.location, po.expected_on, po.notes = supplier, loc, expected, notes
        po.currency = supplier.currency
        po.save()
        po.lines.all().delete()
    PurchaseOrderLine.objects.bulk_create(
        PurchaseOrderLine(
            purchase_order=po,
            variant=v,
            quantity=q,
            unit_cost=c,
            position=i,
            tenant_id=po.tenant_id,
        )
        for i, (v, q, c) in enumerate(lines)
    )
    audit.record(
        "inventory.purchase_order_saved", actor=actor, target=po, changes={"number": po.number}
    )
    return po


@transaction.atomic
def place_purchase_order(actor: User, po: PurchaseOrder) -> PurchaseOrder:
    po = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
    if po.status != PurchaseOrder.Status.DRAFT:
        raise InventoryError("bad_status", "Only draft purchase orders can be placed.", 409)
    po.status, po.ordered_at = PurchaseOrder.Status.ORDERED, timezone.now()
    po.save(update_fields=["status", "ordered_at", "updated_at"])
    audit.record(
        "inventory.purchase_order_placed", actor=actor, target=po, changes={"number": po.number}
    )
    return po


@transaction.atomic
def cancel_purchase_order(actor: User, po: PurchaseOrder) -> PurchaseOrder:
    po = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
    if po.status not in (PurchaseOrder.Status.DRAFT, PurchaseOrder.Status.ORDERED):
        raise InventoryError(
            "bad_status", "Purchase orders with received goods cannot be cancelled.", 409
        )
    po.status = PurchaseOrder.Status.CANCELLED
    po.save(update_fields=["status", "updated_at"])
    audit.record(
        "inventory.purchase_order_cancelled", actor=actor, target=po, changes={"number": po.number}
    )
    return po


def _update_average_cost(variant: ProductVariant, qty: int, unit_cost: Decimal) -> None:
    """Moving average over everything on hand (all locations), weighted by quantity."""
    item = item_for(variant, lock=True)
    on_hand = StockLevel.objects.filter(variant=variant).aggregate(n=Sum("on_hand"))["n"] or 0
    total = on_hand + qty
    if total <= 0:
        return
    item.average_cost = ((item.average_cost * on_hand) + (unit_cost * qty)) / total
    item.average_cost = item.average_cost.quantize(Decimal("0.0001"))
    item.save(update_fields=["average_cost", "updated_at"])


@transaction.atomic
def receive_purchase_order(actor: User, po: PurchaseOrder, data: dict[str, Any]) -> GoodsReceipt:
    """Goods received note: adds stock at the PO's location and updates average cost."""
    po = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
    if po.status not in (PurchaseOrder.Status.ORDERED, PurchaseOrder.Status.PARTIAL):
        raise InventoryError("bad_status", "Place the purchase order before receiving goods.", 409)
    errors: dict[str, str] = {}
    note = _text(data.get("note"), "note", errors, max_length=300)
    po_lines = {str(ln.pk): ln for ln in po.lines.select_for_update().select_related("variant")}
    raw = data.get("lines")
    if not isinstance(raw, list) or not raw:
        errors["lines"] = "Receive at least one item."
        raw = []
    todo: list[tuple[PurchaseOrderLine, int, Batch | None]] = []
    for i, r in enumerate(raw):
        r = r if isinstance(r, dict) else {}
        ln = po_lines.get(str(r.get("line")))
        if ln is None:
            errors[f"lines[{i}].line"] = "Not a line of this purchase order."
            continue
        q = _qty(r.get("quantity"), f"lines[{i}].quantity", errors)
        if q > ln.quantity - ln.received_quantity:
            errors[f"lines[{i}].quantity"] = f"At most {ln.quantity - ln.received_quantity} remain."
        b = _resolve_batch(ln.variant, r, f"lines[{i}].batch", errors, create=True)
        todo.append((ln, q, b))
    if len({ln.pk for ln, _, _ in todo}) != len(todo):
        errors["lines"] = "Each line once per receipt."
    _invalid(errors)
    _not_frozen(po.location_id, [ln.variant_id for ln, _, _ in todo])
    grn = GoodsReceipt.objects.create(
        number=next_number("GRN"),
        purchase_order=po,
        location=po.location,
        note=note,
        created_by_id=actor.pk,
    )
    levels = _lock_levels(
        [(ln.variant_id, po.location_id, b.pk if b else None) for ln, _, b in todo]
    )
    for ln, q, b in todo:
        _update_average_cost(ln.variant, q, ln.unit_cost)
        _apply(
            levels[(ln.variant_id, po.location_id, b.pk if b else None)],
            StockMovement.Kind.RECEIPT,
            on_hand=q,
            actor=actor,
            reference=grn.number,
            unit_cost=ln.unit_cost,
        )
        GoodsReceiptLine.objects.create(receipt=grn, po_line=ln, quantity=q, batch=b)
        ln.received_quantity += q
        ln.save(update_fields=["received_quantity", "updated_at"])
    done = all(ln.received_quantity == ln.quantity for ln in po_lines.values())
    po.status = PurchaseOrder.Status.RECEIVED if done else PurchaseOrder.Status.PARTIAL
    po.save(update_fields=["status", "updated_at"])
    audit.record(
        "inventory.goods_received",
        actor=actor,
        target=po,
        changes={"number": po.number, "receipt": grn.number},
    )
    return grn


# ---------------------------------------------------------------------------
# Reservations (used by checkout in Phase 8)
# ---------------------------------------------------------------------------
def _sellable_batch(q: Q | None = None) -> Q:
    today = timezone.localdate()
    return (
        Q(batch__isnull=True) | Q(batch__expires_on__isnull=True) | Q(batch__expires_on__gte=today)
    )


@transaction.atomic
def reserve(
    variant: ProductVariant,
    quantity: int,
    reference: str,
    *,
    location: Location | None = None,
    ttl: timedelta | None = None,
) -> list[Reservation]:
    """Hold ``quantity`` at one fulfilment location, first-expiry-first-out across batches.

    Untracked variants need no reservation (returns ``[]``). Raises ``insufficient_stock``.
    """
    if quantity < 1 or quantity > MAX_QUANTITY:
        raise InventoryError("invalid", "Quantity out of range.", 400)
    if not variant.track_inventory:
        return []
    ttl = ttl or timedelta(minutes=settings_for_tenant().reservation_minutes)
    candidates = (
        [location]
        if location
        else list(
            Location.objects.filter(is_active=True, fulfils_online=True).order_by(
                "-is_default", "position", "name"
            )
        )
    )
    for loc in candidates:
        keys = list(
            StockLevel.objects.filter(variant=variant, location=loc)
            .filter(_sellable_batch())
            .values_list("variant_id", "location_id", "batch_id")
        )
        if not keys:
            continue
        levels = sorted(
            _lock_levels(keys).values(),
            key=lambda lv: (
                lv.batch.expires_on if lv.batch_id and lv.batch.expires_on else date.max,
                lv.batch_id is not None,
                str(lv.batch_id or ""),
            ),
        )
        if sum(lv.on_hand - lv.reserved for lv in levels) < quantity:
            continue
        out, need = [], quantity
        expires = timezone.now() + ttl
        for lv in levels:
            take = min(need, lv.on_hand - lv.reserved)
            if take <= 0:
                continue
            _apply(lv, StockMovement.Kind.RESERVE, reserved=take, reference=reference)
            out.append(
                Reservation.objects.create(
                    variant=variant,
                    location=loc,
                    batch=lv.batch,
                    quantity=take,
                    reference=reference,
                    expires_at=expires,
                )
            )
            need -= take
            if need == 0:
                return out
    raise InventoryError("insufficient_stock", f"{variant.sku}: not enough stock.", 409)


@transaction.atomic
def reserve_many(
    items: list[tuple[ProductVariant, int]], reference: str, ttl: timedelta | None = None
) -> list[Reservation]:
    """All-or-nothing reservation of several items.

    Items are sorted by variant id, so concurrent orders lock rows in the same order.
    """
    out: list[Reservation] = []
    for variant, qty in sorted(items, key=lambda x: str(x[0].pk)):
        out.extend(reserve(variant, qty, reference, ttl=ttl))
    return out


def _settle(reference: str, status: str, actor: User | None = None) -> int:
    res = list(
        Reservation.objects.select_for_update()
        .filter(reference=reference, status=Reservation.Status.ACTIVE)
        .order_by("id")
    )
    if not res:
        return 0
    levels = _lock_levels([(r.variant_id, r.location_id, r.batch_id) for r in res])
    for r in res:
        lv = levels[(r.variant_id, r.location_id, r.batch_id)]
        if status == Reservation.Status.COMMITTED:
            _apply(
                lv,
                StockMovement.Kind.SALE,
                on_hand=-r.quantity,
                reserved=-r.quantity,
                reference=reference,
                actor=actor,
            )
        else:
            _apply(
                lv,
                StockMovement.Kind.RELEASE,
                reserved=-r.quantity,
                reference=reference,
                actor=actor,
                reason=status,
            )
        r.status = status
        r.save(update_fields=["status", "updated_at"])
    return len(res)


@transaction.atomic
def commit_reservation(reference: str, actor: User | None = None) -> int:
    return _settle(reference, Reservation.Status.COMMITTED, actor)


@transaction.atomic
def release_reservation(reference: str, actor: User | None = None) -> int:
    return _settle(reference, Reservation.Status.RELEASED, actor)


@transaction.atomic
def restock(
    reference: str,
    variant_id: Any,
    quantity: int,
    actor: User | None = None,
    reason: str = "return",
) -> int:
    """Put sold units of ``reference`` back into stock (cancellation or customer return).

    Units go back to the location / batch they were sold from. Each sold unit can be restocked
    once (``returned_quantity``). Returns how many units were restocked.
    """
    rows = list(
        Reservation.objects.select_for_update()
        .filter(reference=reference, variant_id=variant_id, status=Reservation.Status.COMMITTED)
        .order_by("id")
    )
    todo: list[tuple[Reservation, int]] = []
    remaining = quantity
    for r in rows:
        take = min(remaining, r.quantity - r.returned_quantity)
        if take > 0:
            todo.append((r, take))
            remaining -= take
    if not todo:
        return 0
    levels = _lock_levels([(r.variant_id, r.location_id, r.batch_id) for r, _ in todo])
    for r, take in todo:
        _apply(
            levels[(r.variant_id, r.location_id, r.batch_id)],
            StockMovement.Kind.RETURN,
            on_hand=take,
            reference=reference,
            actor=actor,
            reason=reason,
        )
        r.returned_quantity += take
        r.save(update_fields=["returned_quantity", "updated_at"])
    return quantity - remaining


def expire_reservations(now: datetime | None = None) -> int:
    """Celery beat: release expired holds in every tenant (each in its own tenant context)."""
    from apps.tenancy.models import Tenant
    from core.tenant_context import rls_bypass, tenant_context

    now = now or timezone.now()
    with rls_bypass():
        due = list(
            Reservation.objects.filter(status=Reservation.Status.ACTIVE, expires_at__lte=now)
            .values_list("tenant_id", "reference")
            .distinct()
        )
        tenants = {t.pk: t for t in Tenant.objects.filter(pk__in={t for t, _ in due})}
    total = 0
    for tenant_id, reference in due:
        with tenant_context(tenants[tenant_id]):
            total += _settle(reference, Reservation.Status.EXPIRED)
    return total


# ---------------------------------------------------------------------------
# Read models
# ---------------------------------------------------------------------------
@dataclass
class Availability:
    status: str  # in_stock | low_stock | out_of_stock
    quantity: int | None  # only when the store shows quantities (else None)


def availability(variants: list[ProductVariant]) -> dict[Any, Availability]:
    """Sellable stock at active online-fulfilment locations (expired batches excluded)."""
    s = settings_for_tenant()
    tracked = [v.pk for v in variants if v.track_inventory]
    sums: dict[Any, int] = defaultdict(int)
    if tracked:
        rows = (
            StockLevel.objects.filter(
                variant_id__in=tracked, location__is_active=True, location__fulfils_online=True
            )
            .filter(_sellable_batch())
            .values("variant_id")
            .annotate(on_hand=Sum("on_hand"), reserved=Sum("reserved"))
        )
        for r in rows:
            sums[r["variant_id"]] = max(0, (r["on_hand"] or 0) - (r["reserved"] or 0))
    out: dict[Any, Availability] = {}
    for v in variants:
        if not v.track_inventory:
            out[v.pk] = Availability("in_stock", None)
            continue
        n = sums.get(v.pk, 0)
        status = (
            "out_of_stock" if n <= 0 else "low_stock" if n <= s.low_stock_threshold else "in_stock"
        )
        out[v.pk] = Availability(status, n if s.show_quantities else None)
    return out


def low_stock() -> list[dict[str, Any]]:
    """Per-location reorder rules first; otherwise the store-wide threshold on total stock."""
    s = settings_for_tenant()
    levels = (
        StockLevel.objects.filter(location__is_active=True)
        .filter(_sellable_batch())
        .values("variant_id", "location_id")
        .annotate(on_hand=Sum("on_hand"), reserved=Sum("reserved"))
    )
    avail: dict[tuple[Any, Any], int] = {
        (r["variant_id"], r["location_id"]): (r["on_hand"] or 0) - (r["reserved"] or 0)
        for r in levels
    }
    rows: list[dict[str, Any]] = []
    ruled: set[Any] = set()
    for rule in ReorderRule.objects.select_related("variant__product", "location"):
        ruled.add(rule.variant_id)
        a = avail.get((rule.variant_id, rule.location_id), 0)
        if a <= rule.reorder_point:
            rows.append(
                {
                    "variant": rule.variant,
                    "location": rule.location,
                    "available": a,
                    "reorder_point": rule.reorder_point,
                    "suggested_quantity": max(rule.reorder_quantity, rule.reorder_point - a + 1),
                }
            )
    totals: dict[Any, int] = defaultdict(int)
    for (v, _), a in avail.items():
        totals[v] += a
    variants = (
        ProductVariant.objects.filter(
            track_inventory=True, is_active=True, product__status="active"
        )
        .exclude(pk__in=ruled)
        .select_related("product")
    )
    for v in variants:
        a = totals.get(v.pk, 0)
        if a <= s.low_stock_threshold:
            rows.append(
                {
                    "variant": v,
                    "location": None,
                    "available": a,
                    "reorder_point": s.low_stock_threshold,
                    "suggested_quantity": max(1, s.low_stock_threshold * 2 - a),
                }
            )
    return sorted(rows, key=lambda r: (r["available"], r["variant"].sku))


def valuation() -> dict[str, Any]:
    costs = dict(InventoryItem.objects.values_list("variant_id", "average_cost"))
    per_location: dict[Any, Decimal] = defaultdict(Decimal)
    per_variant: dict[Any, tuple[int, Decimal]] = {}
    rows = StockLevel.objects.values("variant_id", "location_id").annotate(n=Sum("on_hand"))
    for r in rows:
        cost = costs.get(r["variant_id"], Decimal("0"))
        value = cost * (r["n"] or 0)
        per_location[r["location_id"]] += value
        q, val = per_variant.get(r["variant_id"], (0, Decimal("0")))
        per_variant[r["variant_id"]] = (q + (r["n"] or 0), val + value)
    q2 = Decimal("0.01")
    return {
        "total_value": sum(per_location.values(), Decimal("0")).quantize(q2),
        "locations": [
            {"location": loc, "value": per_location.get(loc.pk, Decimal("0")).quantize(q2)}
            for loc in Location.objects.all()
        ],
        "variants": per_variant,
        "costs": costs,
    }


def reconcile() -> list[dict[str, Any]]:
    """Balances that differ from the sum of their movements (should always be empty)."""
    sums = {
        (r["variant_id"], r["location_id"], r["batch_id"]): r
        for r in StockMovement.objects.values("variant_id", "location_id", "batch_id").annotate(
            on_hand=Sum("on_hand_change"),
            reserved=Sum("reserved_change"),
            damaged=Sum("damaged_change"),
        )
    }
    out = []
    for lv in StockLevel.objects.all():
        s = sums.get(
            (lv.variant_id, lv.location_id, lv.batch_id),
            {"on_hand": 0, "reserved": 0, "damaged": 0},
        )
        if (lv.on_hand, lv.reserved, lv.damaged) != (
            s["on_hand"] or 0,
            s["reserved"] or 0,
            s["damaged"] or 0,
        ):
            out.append(
                {
                    "level": lv.pk,
                    "balance": (lv.on_hand, lv.reserved, lv.damaged),
                    "ledger": (s["on_hand"], s["reserved"], s["damaged"]),
                }
            )
    return out


def lookup(code: str) -> ProductVariant | None:
    code = (code or "").strip()[:64]
    if not code:
        return None
    return (
        ProductVariant.objects.select_related("product").filter(barcode=code).first()
        or ProductVariant.objects.select_related("product").filter(sku__iexact=code).first()
    )
