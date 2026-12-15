"""Sales analytics computed from orders (read-only, tenant-scoped by RLS like everything else).

A *sale* is an order that was placed and not cancelled before payment: online orders once
confirmed (COD or paid) and every POS sale. Amounts are what customers paid: subtotal minus
discounts plus shipping; refunds are reported separately. Days are counted in the store's
timezone."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.db.models import Count, F, Min, Sum
from django.db.models.functions import Coalesce, TruncDay, TruncMonth, TruncWeek

from apps.orders.models import Order, OrderLine
from core.tenant_context import current_tenant

ZERO = Decimal("0.00")
MAX_DAYS = 366
EXCLUDED = (Order.Status.PENDING_PAYMENT, Order.Status.CANCELLED)


class AnalyticsError(Exception):
    def __init__(self, detail: str, fields: dict[str, str]) -> None:
        super().__init__(detail)
        self.detail, self.fields = detail, fields


@dataclass(frozen=True)
class Range:
    start: date
    end: date  # inclusive
    tz: ZoneInfo

    @property
    def since(self) -> datetime:
        return datetime.combine(self.start, time.min, tzinfo=self.tz)

    @property
    def until(self) -> datetime:
        return datetime.combine(self.end + timedelta(days=1), time.min, tzinfo=self.tz)


def parse_range(raw_from: str | None, raw_to: str | None) -> Range:
    tenant = current_tenant()
    tz = ZoneInfo(getattr(tenant, "timezone", "") or "Asia/Kolkata")
    today = datetime.now(tz).date()
    errors: dict[str, str] = {}

    def _d(raw: str | None, field: str, default: date) -> date:
        if not raw:
            return default
        try:
            return date.fromisoformat(raw)
        except ValueError:
            errors[field] = "Use YYYY-MM-DD."
            return default

    end = _d(raw_to, "to", today)
    start = _d(raw_from, "from", end - timedelta(days=29))
    if start > end:
        errors["from"] = "Must be on or before the end date."
    elif (end - start).days >= MAX_DAYS:
        errors["from"] = f"Choose at most {MAX_DAYS} days."
    if errors:
        raise AnalyticsError("Please fix the dates.", errors)
    return Range(start, end, tz)


def _sales(r: Range):  # type: ignore[no-untyped-def]
    return Order.objects.filter(created_at__gte=r.since, created_at__lt=r.until).exclude(
        status__in=EXCLUDED
    )


def summary(r: Range) -> dict[str, Any]:
    qs = _sales(r)
    agg = qs.aggregate(
        orders=Count("id"),
        gross=Coalesce(Sum("subtotal"), ZERO),
        discounts=Coalesce(Sum("discount_total"), ZERO),
        shipping=Coalesce(Sum("shipping_total"), ZERO),
        net=Coalesce(Sum("total"), ZERO),
        refunds=Coalesce(Sum("refunded_total"), ZERO),
        tax=Coalesce(Sum("tax_total"), ZERO),
    )
    units = OrderLine.objects.filter(order__in=qs).aggregate(u=Coalesce(Sum("quantity"), 0))["u"]
    customers = set(qs.exclude(customer__isnull=True).values_list("customer_id", flat=True))
    first = dict(
        Order.objects.filter(customer_id__in=customers)
        .exclude(status__in=EXCLUDED)
        .values("customer_id")
        .annotate(first=Min("created_at"))
        .values_list("customer_id", "first")
    )
    new = sum(1 for c in customers if first.get(c) and first[c] >= r.since)
    orders = agg["orders"]
    return {
        **agg,
        "units": units,
        "average_order_value": (agg["net"] / orders).quantize(Decimal("0.01")) if orders else ZERO,
        "customers_new": new,
        "customers_returning": len(customers) - new,
        "guest_or_walk_in_orders": qs.filter(customer__isnull=True).count(),
    }


def series(r: Range, interval: str = "day") -> list[dict[str, Any]]:
    trunc = {"day": TruncDay, "week": TruncWeek, "month": TruncMonth}.get(interval, TruncDay)
    rows = (
        _sales(r)
        .annotate(period=trunc("created_at", tzinfo=r.tz))
        .values("period")
        .annotate(
            orders=Count("id"),
            net=Coalesce(Sum("total"), ZERO),
            discounts=Coalesce(Sum("discount_total"), ZERO),
            refunds=Coalesce(Sum("refunded_total"), ZERO),
        )
        .order_by("period")
    )
    by_period = {row["period"].date(): row for row in rows}
    out, cursor = [], r.start
    step = {"week": 7}.get(interval, 1)
    if interval == "week":
        cursor = r.start - timedelta(days=r.start.weekday())
    elif interval == "month":
        cursor = r.start.replace(day=1)
    while cursor <= r.end:  # every period present, zero-filled, so charts have no gaps
        row = by_period.get(cursor, {})
        out.append(
            {
                "period": cursor,
                "orders": row.get("orders", 0),
                "net": row.get("net", ZERO),
                "discounts": row.get("discounts", ZERO),
                "refunds": row.get("refunds", ZERO),
            }
        )
        if interval == "month":
            cursor = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
        else:
            cursor += timedelta(days=step)
    return out


def top_products(r: Range, limit: int = 10) -> list[dict[str, Any]]:
    return list(
        OrderLine.objects.filter(order__in=_sales(r))
        .values("product_name")
        .annotate(
            units=Sum("quantity"),
            sales=Coalesce(Sum(F("line_total") - F("discount_amount")), ZERO),
        )
        .order_by("-sales", "product_name")[:limit]
        .values("product_name", "units", "sales")
    )


def top_categories(r: Range, limit: int = 10) -> list[dict[str, Any]]:
    rows = (
        OrderLine.objects.filter(order__in=_sales(r), product__primary_category__isnull=False)
        .values(category=F("product__primary_category__name"))
        .annotate(
            units=Sum("quantity"),
            sales=Coalesce(Sum(F("line_total") - F("discount_amount")), ZERO),
        )
        .order_by("-sales", "category")[:limit]
    )
    return list(rows)


def by_channel(r: Range) -> list[dict[str, Any]]:
    return list(
        _sales(r)
        .values("channel")
        .annotate(orders=Count("id"), net=Coalesce(Sum("total"), ZERO))
        .order_by("-net")
    )


def by_payment_method(r: Range) -> list[dict[str, Any]]:
    return list(
        _sales(r)
        .values("payment_method")
        .annotate(orders=Count("id"), net=Coalesce(Sum("total"), ZERO))
        .order_by("-net")
    )


def coupons(r: Range, limit: int = 20) -> list[dict[str, Any]]:
    from apps.promotions.models import CouponRedemption

    return list(
        CouponRedemption.objects.filter(order__in=_sales(r))
        .values(name=Coalesce("coupon__code", "coupon__name"))
        .annotate(
            orders=Count("id"),
            discount=Coalesce(Sum(F("discount") + F("shipping_discount")), ZERO),
            sales=Coalesce(Sum("order__total"), ZERO),
        )
        .order_by("-orders")[:limit]
    )


def gst_summary(r: Range) -> list[dict[str, Any]]:
    """GST collected in the range, by rate and by intra-state / inter-state supply (Phase 11).

    Only orders that carry a GST snapshot count. Shipping is included at its own rate. The
    numbers come from the stored order values and are never recomputed.
    """
    from apps.tax.gst import money

    sales = _sales(r).exclude(seller_gstin="")
    rows: dict[tuple[Decimal, str], dict[str, Any]] = {}

    def _row(rate: Decimal, supply: str) -> dict[str, Any]:
        return rows.setdefault(
            (rate, supply),
            {
                "rate": rate,
                "supply": supply,
                "taxable": ZERO,
                "cgst": ZERO,
                "sgst": ZERO,
                "igst": ZERO,
            },
        )

    lines = (
        OrderLine.objects.filter(order__in=sales, gst_rate__isnull=False)
        .annotate(o_pos=F("order__place_of_supply"), o_gstin=F("order__seller_gstin"))
        .values_list("gst_rate", "o_pos", "o_gstin", "taxable_value", "cgst", "sgst", "igst")
    )
    for rate, pos, seller, taxable, cgst, sgst, igst in lines.iterator(chunk_size=2000):
        row = _row(rate, "intra" if pos == seller[:2] else "inter")
        row["taxable"] += taxable
        row["cgst"] += cgst
        row["sgst"] += sgst
        row["igst"] += igst
    shipping = sales.filter(shipping_gst_rate__isnull=False).values_list(
        "shipping_gst_rate", "place_of_supply", "seller_gstin", "shipping_taxable", "shipping_tax"
    )
    for rate, pos, seller, taxable, tax in shipping.iterator(chunk_size=2000):
        intra = pos == seller[:2]
        row = _row(rate, "intra" if intra else "inter")
        row["taxable"] += taxable
        if intra:
            half = money(tax / 2)  # same split as the invoice
            row["cgst"] += half
            row["sgst"] += tax - half
        else:
            row["igst"] += tax
    out = []
    for key in sorted(rows):
        row = rows[key]
        out.append({**row, "tax": row["cgst"] + row["sgst"] + row["igst"]})
    return out


def report(r: Range, interval: str) -> dict[str, Any]:
    return {
        "from": r.start,
        "to": r.end,
        "timezone": str(r.tz),
        "interval": interval,
        "summary": summary(r),
        "series": series(r, interval),
        "top_products": top_products(r),
        "top_categories": top_categories(r),
        "channels": by_channel(r),
        "payment_methods": by_payment_method(r),
        "coupons": coupons(r),
        "gst": gst_summary(r),
    }


EXPORTS = {
    "series": ("period,orders,net_sales,discounts,refunds", lambda r, i: series(r, i)),
    "products": ("product,units,sales", lambda r, i: top_products(r, 1000)),
    "categories": ("category,units,sales", lambda r, i: top_categories(r, 1000)),
    "coupons": ("coupon,orders,discount,sales", lambda r, i: coupons(r, 1000)),
    "gst": ("rate,supply,taxable_value,cgst,sgst,igst,total_tax", lambda r, i: gst_summary(r)),
    "orders": (
        "number,date,channel,status,payment_method,subtotal,discount,shipping,total,refunded,"
        "invoice_number,place_of_supply,buyer_gstin,tax",
        None,
    ),
}


def export_rows(kind: str, r: Range, interval: str) -> tuple[list[str], list[list[Any]]]:
    header, fn = EXPORTS[kind]
    cols = header.split(",")
    if kind == "orders":
        rows = [
            [
                o.number,
                o.created_at.astimezone(r.tz).strftime("%Y-%m-%d %H:%M"),
                o.channel,
                o.status,
                o.payment_method,
                o.subtotal,
                o.discount_total,
                o.shipping_total,
                o.total,
                o.refunded_total,
                o.invoice_number,
                o.place_of_supply,
                o.buyer_gstin,
                o.tax_total,
            ]
            for o in _sales(r).order_by("created_at").iterator(chunk_size=500)
        ]
        return cols, rows
    data = fn(r, interval)  # type: ignore[misc]
    return cols, [list(d.values()) for d in data]


def safe_cell(value: Any) -> Any:
    """CSV injection guard: text starting with = + - @ is prefixed with a quote."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value
