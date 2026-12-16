"""Stock count sheets (Phase 12): plan a count, count (several saves, scanner-friendly), review
the variances, then apply them as ``count`` movements.

Sales never stop for a count. When a line is counted, the on-hand quantity at that moment is
kept as its ``expected`` quantity, so whatever sold before counting is already in it. Applying
moves on-hand by ``counted - expected``, which keeps every sale made after the count as well.

A frozen sheet stops adjustments, damage, write-offs, quick counts, transfers and goods
receipts of its items at its location until it is applied or cancelled.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.catalog.models import Category, ProductVariant
from apps.inventory import services
from apps.inventory.models import (
    CountSheet,
    CountSheetLine,
    InventoryItem,
    StockCount,
    StockCountLine,
    StockLevel,
    StockMovement,
)
from apps.inventory.services import InventoryError

MAX_SHEET_LINES = 2000
MAX_VARIANTS = 500
OPEN = (CountSheet.Status.IN_PROGRESS, CountSheet.Status.REVIEW)
St = CountSheet.Status


def check_not_frozen(location_id: Any, variant_ids: list[Any]) -> None:
    """Refuse a stock change while a frozen count of these items is open at this location."""
    if not variant_ids:
        return
    line = (
        CountSheetLine.objects.select_related("sheet", "variant", "sheet__location")
        .filter(
            sheet__location_id=location_id,
            sheet__freeze=True,
            sheet__status__in=OPEN,
            variant_id__in=list(variant_ids),
        )
        .first()
    )
    if line is not None:
        raise InventoryError(
            "count_in_progress",
            f"{line.variant.sku} at {line.sheet.location.name} is being counted "
            f"({line.sheet.number}). Apply or cancel the count first.",
            409,
        )


def _category_ids(root: Category) -> list[Any]:
    ids, todo = [root.pk], [root.pk]
    while todo:
        todo = list(Category.objects.filter(parent_id__in=todo).values_list("pk", flat=True))
        ids += todo
    return ids


def _get(sheet: CountSheet) -> CountSheet:
    return CountSheet.objects.select_for_update().get(pk=sheet.pk)


@transaction.atomic
def create_sheet(actor: User, data: dict[str, Any]) -> CountSheet:
    errors: dict[str, str] = {}
    loc = services._location(data.get("location"), "location", errors)
    note = services._text(data.get("note"), "note", errors, max_length=300)
    category = None
    if data.get("category"):
        category = (
            Category.objects.filter(pk=data["category"]).first()
            if services._is_uuid(data["category"])
            else None
        )
        if category is None:
            errors["category"] = "Not found."
    raw = data.get("variants")
    variants = ProductVariant.objects.filter(track_inventory=True, is_active=True)
    if isinstance(raw, list) and raw:
        if len(raw) > MAX_VARIANTS or not all(services._is_uuid(v) for v in raw):
            errors["variants"] = f"Choose up to {MAX_VARIANTS} items."
        else:
            variants = variants.filter(pk__in=raw)
    elif category is not None:
        cats = _category_ids(category)
        variants = variants.filter(
            Q(product__primary_category_id__in=cats)
            | Q(product__category_links__category_id__in=cats)
        ).distinct()
    elif loc is not None:
        # The whole location: every tracked item that has stock there (or had).
        variants = variants.filter(stock_levels__location=loc).distinct()
    services._invalid(errors)
    assert loc is not None
    variant_list = list(variants.select_related("product").order_by("product__name", "sku"))
    if raw and len(variant_list) != len(set(map(str, raw))):
        services._invalid({"variants": "Some items do not exist or do not track stock."})
    levels: dict[Any, list[StockLevel]] = {}
    for lv in StockLevel.objects.filter(
        location=loc, variant_id__in=[v.pk for v in variant_list]
    ).order_by("batch__number"):
        levels.setdefault(lv.variant_id, []).append(lv)
    rows: list[tuple[ProductVariant, Any]] = []
    for v in variant_list:
        batch_ids = [lv.batch_id for lv in levels.get(v.pk, [])] or [None]
        rows += [(v, b) for b in dict.fromkeys(batch_ids)]
    if not rows:
        services._invalid({"variants": "Nothing to count here."}, "Nothing to count.")
    if len(rows) > MAX_SHEET_LINES:
        services._invalid(
            {"variants": f"At most {MAX_SHEET_LINES} lines; count a category at a time."}
        )
    sheet = CountSheet.objects.create(
        number=services.next_number("CS"),
        location=loc,
        category=category,
        freeze=bool(data.get("freeze")),
        blind=bool(data.get("blind")),
        note=note,
        created_by_id=actor.pk,
    )
    CountSheetLine.objects.bulk_create(
        [
            CountSheetLine(
                sheet=sheet, variant=v, batch_id=b, position=i, tenant_id=sheet.tenant_id
            )
            for i, (v, b) in enumerate(rows)
        ]
    )
    audit.record(
        "inventory.count_sheet_created",
        actor=actor,
        target=sheet,
        changes={"number": sheet.number, "lines": len(rows), "freeze": sheet.freeze},
    )
    return sheet


def _levels_for(sheet: CountSheet, lines: list[CountSheetLine]) -> dict[Any, StockLevel]:
    return services._lock_levels([(ln.variant_id, sheet.location_id, ln.batch_id) for ln in lines])


@transaction.atomic
def start(actor: User, sheet: CountSheet) -> CountSheet:
    sheet = _get(sheet)
    if sheet.status != St.DRAFT:
        raise InventoryError("bad_status", "Only a draft count can be started.", 409)
    lines = list(sheet.lines.all())
    if sheet.freeze:
        busy = (
            CountSheetLine.objects.filter(
                sheet__location_id=sheet.location_id,
                sheet__freeze=True,
                sheet__status__in=OPEN,
                variant_id__in=[ln.variant_id for ln in lines],
            )
            .exclude(sheet=sheet)
            .select_related("sheet")
            .first()
        )
        if busy is not None:
            raise InventoryError(
                "count_in_progress",
                f"Some items are already being counted ({busy.sheet.number}).",
                409,
            )
    levels = _levels_for(sheet, lines)
    for ln in lines:
        ln.start_on_hand = levels[(ln.variant_id, sheet.location_id, ln.batch_id)].on_hand
    CountSheetLine.objects.bulk_update(lines, ["start_on_hand"])
    sheet.status, sheet.started_at = St.IN_PROGRESS, timezone.now()
    sheet.save(update_fields=["status", "started_at", "updated_at"])
    audit.record("inventory.count_sheet_started", actor=actor, target=sheet)
    return sheet


def _record(sheet: CountSheet, entries: list[tuple[CountSheetLine, int]]) -> None:
    levels = _levels_for(sheet, [ln for ln, _ in entries])
    now = timezone.now()
    for ln, counted in entries:
        ln.counted = counted
        ln.expected = levels[(ln.variant_id, sheet.location_id, ln.batch_id)].on_hand
        ln.counted_at, ln.recount = now, False
        ln.save(update_fields=["counted", "expected", "counted_at", "recount", "updated_at"])


@transaction.atomic
def save_counts(actor: User, sheet: CountSheet, raw: Any) -> CountSheet:
    """Set counted quantities: [{"line": id, "counted": n}]. Saving again overwrites."""
    sheet = _get(sheet)
    if sheet.status != St.IN_PROGRESS:
        raise InventoryError("bad_status", "Start the count before entering quantities.", 409)
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_SHEET_LINES:
        services._invalid({"lines": "Enter at least one quantity."})
    lines = {str(ln.pk): ln for ln in sheet.lines.all()}
    errors: dict[str, str] = {}
    entries: list[tuple[CountSheetLine, int]] = []
    for i, r in enumerate(raw):
        r = r if isinstance(r, dict) else {}
        ln = lines.get(str(r.get("line")))
        counted = r.get("counted")
        if ln is None:
            errors[f"lines[{i}].line"] = "Not a line of this count."
        elif not isinstance(counted, int) or isinstance(counted, bool) or not 0 <= counted <= 10**7:
            errors[f"lines[{i}].counted"] = "A whole number, 0 or more."
        else:
            entries.append((ln, counted))
    services._invalid(errors)
    _record(sheet, entries)
    return sheet


@transaction.atomic
def scan(actor: User, sheet: CountSheet, code: Any, quantity: Any = 1) -> CountSheetLine:
    """Scanner input: add ``quantity`` (default 1) to the item with this barcode or SKU."""
    sheet = _get(sheet)
    if sheet.status != St.IN_PROGRESS:
        raise InventoryError("bad_status", "Start the count before scanning.", 409)
    if not isinstance(quantity, int) or isinstance(quantity, bool) or not 1 <= quantity <= 9999:
        services._invalid({"quantity": "1 to 9999."})
    v = services.lookup(str(code or ""))
    lines = list(sheet.lines.filter(variant=v)) if v is not None else []
    if not lines:
        raise InventoryError("not_on_sheet", "This item is not on this count.", 404)
    if len(lines) > 1:
        raise InventoryError(
            "choose_batch", f"{v.sku} is counted by batch: enter it in its batch row.", 409
        )
    ln = lines[0]
    _record(sheet, [(ln, (ln.counted or 0) + quantity)])
    return ln


@transaction.atomic
def submit(actor: User, sheet: CountSheet) -> CountSheet:
    sheet = _get(sheet)
    if sheet.status != St.IN_PROGRESS:
        raise InventoryError("bad_status", "Only a count in progress can go to review.", 409)
    missing = sheet.lines.filter(counted__isnull=True).count()
    if missing:
        raise InventoryError(
            "not_counted",
            f"{missing} item{'s are' if missing != 1 else ' is'} not counted yet. Enter 0 for "
            "items you did not find.",
            409,
        )
    sheet.status = St.REVIEW
    sheet.save(update_fields=["status", "updated_at"])
    audit.record("inventory.count_sheet_submitted", actor=actor, target=sheet)
    return sheet


@transaction.atomic
def recount(actor: User, sheet: CountSheet, line_ids: Any) -> CountSheet:
    """Send lines back to be counted again: the sheet returns to counting."""
    sheet = _get(sheet)
    if sheet.status != St.REVIEW:
        raise InventoryError("bad_status", "Only a count in review can be recounted.", 409)
    ids = [str(x) for x in line_ids] if isinstance(line_ids, list) else []
    n = sheet.lines.filter(pk__in=[i for i in ids if services._is_uuid(i)]).update(
        counted=None, expected=None, counted_at=None, recount=True, updated_at=timezone.now()
    )
    if not n:
        services._invalid({"lines": "Choose the lines to count again."})
    sheet.status = St.IN_PROGRESS
    sheet.save(update_fields=["status", "updated_at"])
    return sheet


@transaction.atomic
def apply(actor: User, sheet: CountSheet) -> CountSheet:
    """Post the variances as ``count`` movements. Applying twice changes nothing."""
    sheet = _get(sheet)
    if sheet.status == St.APPLIED:
        return sheet
    if sheet.status != St.REVIEW:
        raise InventoryError("bad_status", "Review the count before applying it.", 409)
    lines = list(sheet.lines.select_related("variant"))
    levels = _levels_for(sheet, lines)
    count = StockCount.objects.create(
        number=services.next_number("SC"),
        location_id=sheet.location_id,
        note=f"Count sheet {sheet.number}" + (f": {sheet.note}" if sheet.note else ""),
        created_by_id=actor.pk,
    )
    for ln in lines:
        assert ln.counted is not None and ln.expected is not None
        lv = levels[(ln.variant_id, sheet.location_id, ln.batch_id)]
        diff = ln.counted - ln.expected
        if lv.on_hand + diff < lv.reserved:
            raise InventoryError(
                "below_reserved",
                f"{ln.variant.sku}: the count leaves {lv.on_hand + diff} but {lv.reserved} are "
                "reserved for orders. Recount it.",
                409,
            )
        StockCountLine.objects.create(
            count=count,
            variant_id=ln.variant_id,
            batch_id=ln.batch_id,
            expected=ln.expected,
            counted=ln.counted,
        )
        if diff:
            services._apply(
                lv,
                StockMovement.Kind.COUNT,
                on_hand=diff,
                actor=actor,
                reference=sheet.number,
                note=sheet.note,
            )
    sheet.status, sheet.applied_at, sheet.applied_count = St.APPLIED, timezone.now(), count
    sheet.save(update_fields=["status", "applied_at", "applied_count", "updated_at"])
    audit.record(
        "inventory.count_sheet_applied",
        actor=actor,
        target=sheet,
        changes={"number": sheet.number, "count": count.number},
    )
    return sheet


@transaction.atomic
def cancel(actor: User, sheet: CountSheet) -> CountSheet:
    sheet = _get(sheet)
    if sheet.status in (St.APPLIED, St.CANCELLED):
        raise InventoryError("bad_status", "This count is already closed.", 409)
    sheet.status = St.CANCELLED
    sheet.save(update_fields=["status", "updated_at"])
    audit.record("inventory.count_sheet_cancelled", actor=actor, target=sheet)
    return sheet


def unit_costs(variant_ids: list[Any]) -> dict[Any, Decimal]:
    """Value per unit for the variance table: average cost, else the variant's cost."""
    avg = {
        i.variant_id: i.average_cost
        for i in InventoryItem.objects.filter(variant_id__in=variant_ids, average_cost__gt=0)
    }
    out: dict[Any, Decimal] = {}
    for v in ProductVariant.objects.filter(pk__in=variant_ids).only("pk", "cost"):
        out[v.pk] = Decimal(avg.get(v.pk) or v.cost or 0)
    return out
