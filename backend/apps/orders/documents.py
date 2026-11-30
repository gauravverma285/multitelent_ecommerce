"""PDF invoice and packing slip (ReportLab). Text is drawn as plain strings: no markup is parsed,
so customer-supplied text (names, addresses, personalisation) cannot inject anything."""

from __future__ import annotations

import io
from decimal import Decimal

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from apps.orders.models import Order

W, H = A4
LEFT, RIGHT = 18 * mm, W - 18 * mm


def _money(order: Order, value: Decimal) -> str:
    symbol = "Rs." if order.currency == "INR" else order.currency  # core fonts lack the rupee sign
    return f"{symbol} {value:,.2f}"


def _address(a: dict) -> list[str]:
    lines = [
        a.get("full_name", ""),
        a.get("line1", ""),
        a.get("line2", ""),
        a.get("landmark", ""),
        f"{a.get('city', '')}, {a.get('state', '')} {a.get('postal_code', '')}".strip(", "),
        a.get("country", ""),
        a.get("phone", ""),
    ]
    return [str(x)[:80] for x in lines if x]


class _Doc:
    def __init__(self, title: str, order: Order, store_name: str) -> None:
        self.buf = io.BytesIO()
        self.c = canvas.Canvas(self.buf, pagesize=A4)
        self.c.setTitle(f"{title} {order.number}")
        self.c.setAuthor(store_name[:80])
        self.order, self.title, self.store = order, title, store_name
        self.y = H - 20 * mm
        self._header()

    def _header(self) -> None:
        c = self.c
        c.setFont("Helvetica-Bold", 16)
        c.drawString(LEFT, self.y, self.store[:60])
        c.setFont("Helvetica-Bold", 13)
        c.drawRightString(RIGHT, self.y, self.title)
        self.y -= 7 * mm
        c.setFont("Helvetica", 9)
        c.drawRightString(RIGHT, self.y, f"Order {self.order.number}")
        self.y -= 4.5 * mm
        c.drawRightString(RIGHT, self.y, f"Date {self.order.created_at:%d %b %Y}")
        self.y -= 10 * mm

    def text(self, value: str, x: float = LEFT, size: float = 9, bold: bool = False) -> None:
        self.c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        self.c.drawString(x, self.y, value[:110])

    def newline(self, step: float = 4.6) -> None:
        self.y -= step * mm
        if self.y < 25 * mm:
            self.c.showPage()
            self.y = H - 20 * mm
            self._header()

    def finish(self) -> bytes:
        self.c.setFont("Helvetica", 7.5)
        self.c.setFillColor(colors.grey)
        self.c.drawString(
            LEFT, 12 * mm, f"{self.store[:60]} - generated document, valid without signature."
        )
        self.c.save()
        return self.buf.getvalue()


def _addresses(d: _Doc) -> None:
    top = d.y
    d.text("Ship to", bold=True)
    for line in _address(d.order.shipping_address):
        d.newline()
        d.text(line)
    bottom = d.y
    d.y = top
    d.text("Bill to", x=W / 2, bold=True)
    for line in _address(d.order.billing_address):
        d.newline()
        d.text(line, x=W / 2)
    d.y = min(bottom, d.y)
    d.newline(9)


def invoice_pdf(order: Order, store_name: str) -> bytes:
    d = _Doc("INVOICE", order, store_name)
    _addresses(d)
    d.text("Item", bold=True)
    d.text("Qty", x=RIGHT - 70 * mm, bold=True)
    d.text("Unit price", x=RIGHT - 55 * mm, bold=True)
    d.c.setFont("Helvetica-Bold", 9)
    d.c.drawRightString(RIGHT, d.y, "Amount")
    d.newline(2)
    d.c.line(LEFT, d.y, RIGHT, d.y)
    for ln in order.lines.all():
        d.newline(5)
        name = ln.product_name + (f" ({ln.variant_label})" if ln.variant_label else "")
        d.text(name[:60])
        d.text(str(ln.quantity), x=RIGHT - 70 * mm)
        d.text(_money(order, ln.unit_price), x=RIGHT - 55 * mm)
        d.c.drawRightString(RIGHT, d.y, _money(order, ln.line_total))
        d.newline()
        d.text(f"SKU {ln.sku}", size=7.5)
        for c in ln.customization or []:
            d.newline()
            d.text(f"{c.get('label', '')}: {c.get('value', '')}"[:90], size=7.5)
    d.newline(3)
    d.c.line(RIGHT - 80 * mm, d.y, RIGHT, d.y)
    for label, value, bold in (
        ("Subtotal", order.subtotal, False),
        ("Shipping", order.shipping_total, False),
        ("Total", order.total, True),
        ("Refunded", order.refunded_total, False),
    ):
        if label == "Refunded" and not value:
            continue
        d.newline(5)
        d.text(label, x=RIGHT - 80 * mm, bold=bold)
        d.c.setFont("Helvetica-Bold" if bold else "Helvetica", 9)
        d.c.drawRightString(RIGHT, d.y, _money(order, value))
    d.newline(8)
    d.text(f"Payment: {order.get_payment_method_display()} - {order.get_payment_status_display()}")
    d.newline()
    d.text("Prices include applicable taxes.", size=8)
    return d.finish()


def packing_slip_pdf(order: Order, store_name: str) -> bytes:
    d = _Doc("PACKING SLIP", order, store_name)
    _addresses(d)
    d.text("Item", bold=True)
    d.text("SKU", x=RIGHT - 70 * mm, bold=True)
    d.c.setFont("Helvetica-Bold", 9)
    d.c.drawRightString(RIGHT, d.y, "Qty")
    d.newline(2)
    d.c.line(LEFT, d.y, RIGHT, d.y)
    for ln in order.lines.filter(requires_shipping=True):
        d.newline(5)
        d.text((ln.product_name + (f" ({ln.variant_label})" if ln.variant_label else ""))[:60])
        d.text(ln.sku, x=RIGHT - 70 * mm)
        d.c.setFont("Helvetica", 9)
        d.c.drawRightString(RIGHT, d.y, str(ln.quantity))
        for c in ln.customization or []:
            d.newline()
            d.text(f"{c.get('label', '')}: {c.get('value', '')}"[:90], size=7.5)
    if order.customer_note:
        d.newline(9)
        d.text("Customer note", bold=True)
        d.newline()
        d.text(order.customer_note[:110])
    return d.finish()
