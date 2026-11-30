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
    offer = f" ({order.coupon_code})" if order.coupon_code else ""
    for label, value, bold in (
        ("Subtotal", order.subtotal, False),
        (f"Discount{offer}", -order.discount_total, False),
        ("Shipping", order.shipping_total + order.shipping_discount, False),
        (f"Shipping discount{offer}", -order.shipping_discount, False),
        ("Total", order.total, True),
        ("Refunded", order.refunded_total, False),
    ):
        if label.startswith(("Refunded", "Discount", "Shipping discount")) and not value:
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


def shipping_label_pdf(shipment, store_name: str, sender: dict | None = None) -> bytes:  # type: ignore[no-untyped-def]
    """4x6-inch shipping label: sender, receiver, order / shipment numbers, weight, barcode."""
    from reportlab.graphics.barcode import code128

    order = shipment.order
    size = (4 * 72, 6 * 72)  # 4 x 6 inches
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=size)
    c.setTitle(f"Label {shipment.number}")
    w, h = size
    y = h - 24
    c.setFont("Helvetica-Bold", 11)
    c.drawString(14, y, store_name[:40])
    y -= 22
    c.setFont("Helvetica-Bold", 9)
    c.drawString(14, y, "SHIP TO")
    for line in _address(order.shipping_address):
        y -= 12
        c.setFont("Helvetica", 10)
        c.drawString(14, y, line[:48])
    y -= 22
    c.setFont("Helvetica-Bold", 9)
    c.drawString(14, y, "FROM")
    for line in _address(sender or {"full_name": store_name})[:5]:
        y -= 11
        c.setFont("Helvetica", 8.5)
        c.drawString(14, y, line[:55])
    grams = sum(
        (sl.order_line.variant.weight_grams or 0) * sl.quantity
        for sl in shipment.lines.select_related("order_line__variant")
        if sl.order_line.variant is not None
    )
    y -= 20
    c.setFont("Helvetica", 9)
    c.drawString(14, y, f"Order {order.number}   Shipment {shipment.number}")
    y -= 12
    weight = f"{grams / 1000:.2f} kg" if grams else "not set"
    cod = order.payment_method == "cod" and order.payment_status == "cod_pending"
    c.drawString(
        14,
        y,
        f"Weight {weight}   " + (f"COLLECT {_money(order, order.total)}" if cod else "PREPAID"),
    )
    if shipment.carrier or shipment.tracking_number:
        y -= 12
        c.drawString(14, y, f"{shipment.carrier} {shipment.tracking_number}"[:55])
    barcode = code128.Code128(shipment.number, barHeight=42, barWidth=1.1)
    barcode.drawOn(c, (w - barcode.width) / 2, 30)
    c.setFont("Helvetica", 8)
    c.drawCentredString(w / 2, 18, shipment.number)
    c.save()
    return buf.getvalue()


def receipt_pdf(order: Order, store_name: str, change_due: Decimal | None = None) -> bytes:
    """80 mm point-of-sale receipt; the page height grows with the number of lines."""
    lines = list(order.lines.all())
    width = 80 * mm
    height = (95 + 9 * len(lines) + (10 if order.discount_total else 0)) * mm
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(width, height))
    c.setTitle(f"Receipt {order.number}")
    left, right = 4 * mm, width - 4 * mm
    y = height - 8 * mm

    def row(text: str, value: str = "", *, bold: bool = False, size: float = 8) -> None:
        nonlocal y
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.drawString(left, y, text[:42])
        if value:
            c.drawRightString(right, y, value)
        y -= size * 0.5 * mm + 2.2 * mm

    c.setFont("Helvetica-Bold", 11)
    c.drawCentredString(width / 2, y, store_name[:32])
    y -= 6 * mm
    loc = order.shipping_address or {}
    for text in _address({k: loc.get(k, "") for k in ("line1", "city", "state", "postal_code")}):
        c.setFont("Helvetica", 7.5)
        c.drawCentredString(width / 2, y, text[:48])
        y -= 3.6 * mm
    y -= 2 * mm
    row(f"Receipt {order.number}")
    row(order.created_at.strftime("%d %b %Y %H:%M"))
    c.line(left, y + 1.5 * mm, right, y + 1.5 * mm)
    y -= 1 * mm
    for ln in lines:
        row(f"{ln.quantity} x {ln.product_name}"[:40], _money(order, ln.line_total))
        if ln.variant_label:
            row(f"   {ln.variant_label}"[:40], size=7)
    c.line(left, y + 1.5 * mm, right, y + 1.5 * mm)
    y -= 1 * mm
    row("Subtotal", _money(order, order.subtotal))
    if order.discount_total:
        code = f" ({order.coupon_code})" if order.coupon_code else ""
        row(f"Discount{code}", "-" + _money(order, order.discount_total))
    row("Total", _money(order, order.total), bold=True, size=10)
    row(f"Paid: {order.get_payment_method_display()}")
    if change_due:
        row("Change", _money(order, change_due))
    y -= 2 * mm
    c.setFont("Helvetica", 7.5)
    c.drawCentredString(width / 2, y, "Prices include taxes. Thank you!")
    c.save()
    return buf.getvalue()
