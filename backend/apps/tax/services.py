"""GST for orders: store settings, rate lookup, tax snapshot on orders, and invoice numbers.

Tax is worked out once, when the order is created, from the amounts the customer pays: line
total minus the line's discount share, plus shipping after the shipping discount. The result is
stored on the order and its lines, and invoices, analytics and CSV read only those stored values.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.catalog.attributes import AttributeValueError, clean_text
from apps.tax import gst
from apps.tax.models import InvoiceSequence, TaxSettings
from core.tenant_context import current_tenant, require_tenant_id

if TYPE_CHECKING:
    from apps.catalog.models import Product
    from apps.orders.models import Order


class TaxError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
def _text(
    value: Any, field: str, errors: dict[str, str], *, max_length: int, multiline: bool = False
) -> str:
    try:
        return clean_text(
            "" if value is None else str(value), max_length=max_length, multiline=multiline
        )
    except AttributeValueError as exc:
        errors[field] = str(exc)
        return ""


def settings_for_tenant() -> TaxSettings:
    obj = TaxSettings.objects.first()
    if obj is None:
        TaxSettings.objects.bulk_create(
            [TaxSettings(tenant_id=require_tenant_id())], ignore_conflicts=True
        )
        obj = TaxSettings.objects.get()
    return obj


def public_settings(s: TaxSettings) -> dict[str, Any]:
    return {
        "gst_enabled": s.gst_enabled,
        "gstin": s.gstin,
        "legal_name": s.legal_name,
        "address": s.address,
        "state_code": s.state_code,
        "state_name": gst.STATE_NAMES.get(s.state_code, ""),
        "shipping_gst_rate": s.shipping_gst_rate,
        "invoice_prefix": s.invoice_prefix,
        "allowed_rates": [str(r) for r in gst.ALLOWED_RATES],
    }


def clean_rate(value: Any, field: str, errors: dict[str, str]) -> Decimal | None:
    """A GST rate from user input: one of the allowed slabs, or None for "not set"."""
    if value is None or value == "":
        return None
    try:
        rate = Decimal(str(value))
    except (InvalidOperation, ValueError):
        rate = Decimal("-1")
    if rate not in gst.ALLOWED_RATES:
        errors[field] = "Choose a GST rate: " + ", ".join(f"{r}%" for r in gst.ALLOWED_RATES) + "."
        return None
    return rate


def clean_hsn(value: Any, field: str, errors: dict[str, str]) -> str:
    code = str(value or "").strip().replace(" ", "")
    if code and not gst.HSN_RE.match(code):
        errors[field] = "Enter a 4, 6 or 8 digit HSN / SAC code."
    return code


@transaction.atomic
def update_settings(actor: Any, data: dict[str, Any]) -> TaxSettings:
    s = TaxSettings.objects.select_for_update().get(pk=settings_for_tenant().pk)
    errors: dict[str, str] = {}
    changed: list[str] = []
    if "gstin" in data:
        gstin = str(data["gstin"] or "").strip().upper()
        if gstin:
            problem = gst.gstin_problem(gstin)
            if problem:
                errors["gstin"] = problem
        s.gstin = gstin
        s.state_code = gstin[:2] if gstin and "gstin" not in errors else ""
        changed += ["gstin", "state_code"]
    if "legal_name" in data:
        s.legal_name = _text(data["legal_name"], "legal_name", errors, max_length=200)
        changed.append("legal_name")
    if "address" in data:
        s.address = _text(data["address"], "address", errors, max_length=500, multiline=True)
        changed.append("address")
    if "shipping_gst_rate" in data:
        rate = clean_rate(data["shipping_gst_rate"], "shipping_gst_rate", errors)
        if rate is None and "shipping_gst_rate" not in errors:
            errors["shipping_gst_rate"] = "Choose the GST rate charged on shipping."
        s.shipping_gst_rate = rate if rate is not None else s.shipping_gst_rate
        changed.append("shipping_gst_rate")
    if "invoice_prefix" in data:
        prefix = str(data["invoice_prefix"] or "").strip().upper()
        if not prefix or not prefix.replace("-", "").isalnum() or len(prefix) > 10:
            errors["invoice_prefix"] = "Use 1 to 10 letters, digits or dashes."
        else:
            s.invoice_prefix = prefix
        changed.append("invoice_prefix")
    if "gst_enabled" in data:
        s.gst_enabled = bool(data["gst_enabled"])
        changed.append("gst_enabled")
    if s.gst_enabled and not errors:
        for field, label in (
            ("gstin", "GSTIN"),
            ("legal_name", "legal name"),
            ("address", "address"),
        ):
            if not getattr(s, field):
                errors[field] = f"The {label} is needed to issue tax invoices."
    if errors:
        raise TaxError("invalid", "Please fix the highlighted fields.", 400, errors)
    s.save()
    audit.record(
        "tax.settings_updated",
        actor=actor,
        target=s,
        changes={k: str(getattr(s, k)) for k in sorted(set(changed))},
    )
    return s


# ---------------------------------------------------------------------------
# Rates
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ProductTax:
    hsn_code: str
    rate: Decimal | None


def rates_for(products: list[Product]) -> dict[Any, ProductTax]:
    """HSN code and rate per product: the product's own, else its nearest category's.

    Two queries whatever the number of products (primary categories, then their ancestors).
    """
    from apps.catalog.models import Category

    primary_ids = {p.primary_category_id for p in products if p.primary_category_id}
    paths = dict(Category.objects.filter(pk__in=primary_ids).values_list("id", "path"))
    keys = {k for path in paths.values() for k in path.split("/") if k}
    cats = {
        c.pk.hex: c
        for c in Category.objects.filter(pk__in=[uuid.UUID(k) for k in keys]).only(
            "id", "hsn_code", "gst_rate"
        )
    }
    out: dict[Any, ProductTax] = {}
    for p in products:
        hsn, rate = p.hsn_code, p.gst_rate
        path = paths.get(p.primary_category_id, "")
        for key in reversed([k for k in path.split("/") if k]):  # nearest category first
            c = cats.get(key)
            if c is None:
                continue
            hsn = hsn or c.hsn_code
            rate = rate if rate is not None else c.gst_rate
        out[p.pk] = ProductTax(hsn, rate)
    return out


def missing_rates(products: list[Product]) -> list[Product]:
    """Products that cannot be sold while GST is on, because no rate applies to them."""
    s = settings_for_tenant()
    if not s.gst_enabled:
        return []
    rates = rates_for(products)
    return [p for p in products if rates[p.pk].rate is None]


# ---------------------------------------------------------------------------
# Orders
# ---------------------------------------------------------------------------
def apply_to_order(order: Order, buyer_gstin: str = "") -> None:
    """Snapshot GST on a new order and its lines. No-op while the store has GST off."""
    s = settings_for_tenant()
    if not s.gst_enabled:
        return
    lines = list(order.lines.select_related("product"))
    rates = rates_for([ln.product for ln in lines if ln.product is not None])
    ships = any(ln.requires_shipping for ln in lines)
    pos = gst.place_of_supply(order.shipping_address if ships else order.billing_address)
    pos = pos or s.state_code
    intra = pos == s.state_code
    tax_total = gst.ZERO
    for ln in lines:
        info = rates.get(ln.product_id) if ln.product_id else None
        if info is None or info.rate is None:
            raise TaxError("tax_setup", f"No GST rate is set for {ln.product_name}.", 409)
        part = gst.split(ln.line_total - ln.discount_amount, info.rate, intra_state=intra)
        ln.hsn_code, ln.gst_rate = info.hsn_code, info.rate
        ln.taxable_value, ln.cgst, ln.sgst, ln.igst = part.taxable, part.cgst, part.sgst, part.igst
        tax_total += part.tax
        ln.save(
            update_fields=[
                "hsn_code",
                "gst_rate",
                "taxable_value",
                "cgst",
                "sgst",
                "igst",
                "updated_at",
            ]
        )
    ship = gst.split(order.shipping_total, s.shipping_gst_rate, intra_state=intra)
    order.place_of_supply = pos
    order.seller_gstin = s.gstin
    order.buyer_gstin = buyer_gstin
    order.shipping_gst_rate = s.shipping_gst_rate if order.shipping_total > 0 else None
    order.shipping_taxable = ship.taxable
    order.shipping_tax = ship.tax
    order.tax_total = tax_total + ship.tax
    order.save(
        update_fields=[
            "place_of_supply",
            "seller_gstin",
            "buyer_gstin",
            "shipping_gst_rate",
            "shipping_taxable",
            "shipping_tax",
            "tax_total",
            "updated_at",
        ]
    )


def clean_buyer_gstin(value: Any) -> str:
    gstin = str(value or "").strip().upper()
    if gstin:
        problem = gst.gstin_problem(gstin)
        if problem:
            raise TaxError("invalid", problem, 400, {"buyer_gstin": problem})
    return gstin


def assign_invoice_number(order: Order) -> None:
    """Give a GST order the next number of its financial year's series (gapless, locked)."""
    if order.invoice_number or not order.seller_gstin:
        return
    s = settings_for_tenant()
    tenant = current_tenant()
    tz = ZoneInfo(getattr(tenant, "timezone", "") or "Asia/Kolkata")
    today = timezone.now().astimezone(tz).date()
    fy = gst.financial_year(today)
    with transaction.atomic():
        InvoiceSequence.objects.bulk_create(
            [InvoiceSequence(tenant_id=require_tenant_id(), financial_year=fy)],
            ignore_conflicts=True,
        )
        seq = InvoiceSequence.objects.select_for_update().get(financial_year=fy)
        seq.last_number += 1
        seq.save(update_fields=["last_number", "updated_at"])
        order.invoice_number = f"{s.invoice_prefix}/{fy}/{seq.last_number:05d}"
        order.invoice_date = today
        order.save(update_fields=["invoice_number", "invoice_date", "updated_at"])
