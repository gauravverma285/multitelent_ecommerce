"""Phase 11: GST tax engine, invoice numbers, tax invoice and the GST report."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import base64
import re
import threading
import zlib
from datetime import date
from decimal import Decimal

import pytest
from django.db import connection

from apps.orders.models import Order
from apps.tax import gst
from apps.tax.models import InvoiceSequence
from apps.tax.services import assign_invoice_number
from core.tenant_context import tenant_context

from .test_phase5_catalog import C, call, make_product
from .test_phase8_orders import (  # noqa: F401  (``shop`` is a fixture)
    ADDRESS,
    add,
    checkout,
    customer,
    paid_online_order,
    shop,
    store,
)
from .test_phase10_pos import enable_pos, sale, till  # noqa: F401

pytestmark = pytest.mark.django_db

KA = "29AAPFU0939F1Z" + gst.gstin_checksum("29AAPFU0939F1Z")  # Karnataka (store's state)
MH = "27AAPFU0939F1ZV"  # Maharashtra
MUMBAI = {**ADDRESS, "city": "Mumbai", "state": "Maharashtra", "postal_code": "400001"}


def enable_gst(client, staff, **over):
    data = {
        "gst_enabled": True,
        "gstin": KA,
        "legal_name": "Alpha Traders Pvt Ltd",
        "address": "1 Residency Road\nBengaluru 560025",
        **over,
    }
    r = call(client, "patch", "/settings/tax", staff, data)
    assert r.status_code == 200, r.json()
    return r.json()


def set_rate(client, staff, product, rate, hsn="6912"):
    detail = call(client, "get", f"{C}/products/{product['id']}", staff).json()
    payload = {k: detail[k] for k in ("name", "slug", "type", "fulfilment", "status", "attributes")}
    payload["variants"] = [
        {k: v[k] for k in ("id", "sku", "price", "options", "is_active", "is_default") if k in v}
        for v in detail["variants"]
    ]
    payload.update(gst_rate=rate, hsn_code=hsn)
    r = call(client, "put", f"{C}/products/{product['id']}", staff, payload)
    assert r.status_code == 200, r.json()
    return r.json()


def pdf_text(body: bytes) -> str:
    """Text drawn on the pages of a ReportLab PDF (ASCII85 + Flate page streams)."""
    out = []
    for raw in re.findall(rb"stream\r?\n(.*?)endstream", body, re.S):
        data = raw.strip()
        try:
            if data.endswith(b"~>"):
                data = base64.a85decode(data, adobe=True)
            out.append(zlib.decompress(data).decode("latin-1"))
        except (ValueError, zlib.error):
            continue
    return "\n".join(out).replace("\\(", "(").replace("\\)", ")")


# ---------------------------------------------------------------------------
# Pure arithmetic
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("net", "rate", "taxable", "half"),
    [
        ("118.00", "18", "100.00", "9.00"),
        ("99.99", "12", "89.28", "5.36"),
        ("0.01", "5", "0.01", "0.00"),
        ("1050.00", "5", "1000.00", "25.00"),
        ("250.00", "0", "250.00", "0.00"),
    ],
)
def test_split_always_adds_back_to_the_amount_charged(net, rate, taxable, half) -> None:
    intra = gst.split(Decimal(net), Decimal(rate), intra_state=True)
    inter = gst.split(Decimal(net), Decimal(rate), intra_state=False)
    assert intra.taxable == inter.taxable == Decimal(taxable)
    assert intra.cgst == Decimal(half)
    assert intra.taxable + intra.cgst + intra.sgst == Decimal(net)  # halves add up exactly
    assert inter.taxable + inter.igst == Decimal(net) and inter.cgst == inter.sgst == 0


def test_gstin_validation_and_place_of_supply() -> None:
    assert gst.gstin_problem(MH) == "" and gst.gstin_problem(KA) == ""
    assert "check character" in gst.gstin_problem(MH[:-1] + "A")
    assert "15-character" in gst.gstin_problem("27AAPFU0939F1Z")
    bad_state = "99AAPFU0939F1Z"
    assert "state code" in gst.gstin_problem(bad_state + gst.gstin_checksum(bad_state))
    assert gst.place_of_supply(ADDRESS) == "29"
    assert gst.place_of_supply({**ADDRESS, "country": "US"}) == "96"
    assert gst.financial_year(date(2027, 3, 31)) == "2026-27"
    assert gst.financial_year(date(2027, 4, 1)) == "2027-28"
    assert gst.amount_in_words(Decimal("100500.50")) == (
        "Rupees One Lakh Five Hundred and Fifty Paise Only"
    )


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
def test_settings_validate_and_are_off_by_default(client, shop) -> None:
    staff = shop["staff"]
    s = call(client, "get", "/settings/tax", staff).json()
    assert s["gst_enabled"] is False and s["shipping_gst_rate"] == "18.00"
    r = call(client, "patch", "/settings/tax", staff, {"gst_enabled": True})
    assert r.status_code == 400 and "gstin" in r.json()["fields"]
    r = call(client, "patch", "/settings/tax", staff, {"gstin": MH[:-1] + "A"})
    assert r.status_code == 400
    r = call(client, "patch", "/settings/tax", staff, {"shipping_gst_rate": "7"})
    assert r.status_code == 400
    assert store(client, "get", "/checkout/options").json()["gst_enabled"] is False
    s = enable_gst(client, staff)
    assert s["state_code"] == "29" and s["state_name"] == "Karnataka"
    assert store(client, "get", "/checkout/options").json()["gst_enabled"] is True


def test_gst_off_leaves_orders_exactly_as_before(client, shop, tenant_a, make_customer) -> None:
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"])
    order = checkout(client, token).json()["order"]
    assert order["tax_total"] == "0.00" and order["invoice_number"] == ""
    assert order["lines"][0]["gst_rate"] is None


# ---------------------------------------------------------------------------
# Orders
# ---------------------------------------------------------------------------
def test_intra_state_order_splits_cgst_and_sgst(client, shop, tenant_a, make_customer) -> None:
    staff = shop["staff"]
    enable_gst(client, staff)
    set_rate(client, staff, shop["product"], "12")
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 2)  # 500 + 50 shipping
    order = checkout(client, token).json()["order"]
    ln = order["lines"][0]
    assert (ln["hsn_code"], ln["gst_rate"]) == ("6912", "12.00")
    assert (ln["taxable_value"], ln["cgst"], ln["sgst"], ln["igst"]) == (
        "446.43",
        "26.79",
        "26.78",
        "0.00",
    )
    assert (order["shipping_gst_rate"], order["shipping_tax"]) == ("18.00", "7.63")
    assert order["tax_total"] == "61.20"  # 53.57 + 7.63
    assert order["total"] == "550.00"  # prices are tax-inclusive: nothing changes for the buyer
    assert order["place_of_supply"] == "29" and order["seller_gstin"] == KA
    assert order["invoice_number"].startswith("INV/") and order["invoice_number"].endswith("/00001")


def test_inter_state_order_uses_igst_and_discount_comes_off_first(
    client, shop, tenant_a, make_customer
) -> None:
    staff = shop["staff"]
    enable_gst(client, staff)
    set_rate(client, staff, shop["product"], "18")
    r = call(
        client,
        "post",
        "/marketing/coupons",
        staff,
        {"code": "TEN", "name": "Ten off", "kind": "percentage", "value": "10"},
    )
    assert r.status_code == 201, r.json()
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 4)  # 1000: free shipping
    assert store(client, "post", "/cart/coupon", token, {"code": "TEN"}).status_code == 200
    r = store(
        client,
        "post",
        "/checkout",
        token,
        {"payment_method": "cod", "address": MUMBAI, "buyer_gstin": MH},
    )
    order = r.json()["order"]
    ln = order["lines"][0]
    assert ln["discount_amount"] == "100.00"
    assert (ln["taxable_value"], ln["igst"], ln["cgst"]) == ("762.71", "137.29", "0.00")
    assert order["place_of_supply"] == "27" and order["buyer_gstin"] == MH
    assert order["tax_total"] == "137.29" and order["total"] == "900.00"


def test_bad_buyer_gstin_is_rejected(client, shop, tenant_a, make_customer) -> None:
    enable_gst(client, shop["staff"])
    set_rate(client, shop["staff"], shop["product"], "5")
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"])
    r = checkout(client, token, buyer_gstin="27AAPFU0939F1ZX")
    assert r.status_code == 400 and "buyer_gstin" in r.json()["fields"]


def test_category_rate_applies_and_missing_rate_blocks_checkout(
    client, shop, tenant_a, make_customer
) -> None:
    staff = shop["staff"]
    enable_gst(client, staff)
    missing = call(client, "get", "/tax/missing-products", staff).json()
    assert [p["name"] for p in missing] == ["Mug"]
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"])
    r = checkout(client, token)
    assert r.status_code == 409 and r.json()["code"] == "tax_setup"
    assert "GST" not in r.json()["detail"]  # the shopper never sees the set-up detail

    parent = call(client, "post", f"{C}/categories", staff, {"name": "Home", "gst_rate": "5"})
    child = call(
        client,
        "post",
        f"{C}/categories",
        staff,
        {"name": "Kitchen", "parent": parent.json()["id"], "hsn_code": "691200"},
    ).json()
    mug = make_product(
        client,
        staff,
        name="Bowl",
        status="active",
        primary_category=child["id"],
        variants=[{"sku": "BOWL", "price": "105"}],
    )
    assert call(client, "get", "/tax/missing-products", staff).json()[0]["name"] == "Mug"
    with tenant_context(tenant_a.tenant):
        from apps.catalog.models import Product
        from apps.tax.services import rates_for

        p = Product.objects.get(pk=mug["id"])
        info = rates_for([p])[p.pk]
    assert (info.hsn_code, info.rate) == ("691200", Decimal("5.00"))  # nearest HSN, parent's rate


def test_invoice_numbers_are_gapless_per_store(client, shop, tenant_a, make_customer) -> None:
    staff = shop["staff"]
    enable_gst(client, staff, invoice_prefix="AT")
    set_rate(client, staff, shop["product"], "12")
    token = customer(client, make_customer, tenant_a)
    numbers = []
    for _ in range(2):
        add(client, token, shop["variant"])
        numbers.append(checkout(client, token).json()["order"]["invoice_number"])
    # Online orders only get a number once paid.
    add(client, token, shop["variant"])
    r = checkout(client, token, "razorpay")
    assert r.json()["order"]["invoice_number"] == ""
    paid = paid_online_order(client, token, shop)
    numbers.append(paid["invoice_number"])
    assert [n.rsplit("/", 1)[1] for n in numbers] == ["00001", "00002", "00003"]
    assert all(n.startswith("AT/") for n in numbers)


@pytest.mark.django_db(transaction=True)
def test_invoice_sequence_is_safe_under_concurrency(tenant_a) -> None:
    with tenant_context(tenant_a.tenant):
        from apps.tax.services import settings_for_tenant

        s = settings_for_tenant()
        s.gstin, s.gst_enabled = KA, True
        s.save()
        orders = [
            Order.objects.create(
                number=f"ORD-{9000 + i}",
                email="x@example.com",
                status=Order.Status.CONFIRMED,
                payment_method="cod",
                payment_status="cod_pending",
                subtotal=Decimal("10"),
                total=Decimal("10"),
                shipping_address={},
                billing_address={},
                seller_gstin=KA,
            )
            for i in range(6)
        ]
    errors = []

    def work(order):
        try:
            with tenant_context(tenant_a.tenant):
                assign_invoice_number(order)
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=work, args=(o,)) for o in orders]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    with tenant_context(tenant_a.tenant):
        got = sorted(int(o.invoice_number[-5:]) for o in Order.objects.filter(seller_gstin=KA))
        assert got == [1, 2, 3, 4, 5, 6]
        assert InvoiceSequence.objects.get().last_number == 6


def test_tax_invoice_pdf_and_gst_report(client, shop, tenant_a, make_customer) -> None:
    staff = shop["staff"]
    enable_gst(client, staff)
    set_rate(client, staff, shop["product"], "12")
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 2)
    order = checkout(client, token).json()["order"]
    pdf = call(client, "get", f"/orders/{order['id']}/invoice", staff)
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    text = pdf_text(pdf.content)
    for expected in (
        "TAX INVOICE",
        f"GSTIN: {KA}",
        order["invoice_number"],
        "Karnataka (29)",
        "6912",
        "446.43",
        "26.79",
        "Rupees Five Hundred Fifty Only",
    ):
        assert expected in text, expected

    report = call(client, "get", "/analytics/sales", staff).json()
    assert report["summary"]["tax"] == "61.20"
    rows = {(r["rate"], r["supply"]): r for r in report["gst"]}
    assert rows[("12.00", "intra")]["taxable"] == "446.43"
    assert rows[("18.00", "intra")]["tax"] == "7.63"  # shipping
    csv = call(client, "get", "/analytics/export?report=gst", staff)
    assert csv.status_code == 200 and b"rate,supply,taxable_value" in csv.content


def test_pos_sale_is_taxed_at_the_shop(client, till, tenant_a) -> None:
    staff = till["staff"]
    enable_gst(client, staff)
    r = sale(client, staff, till["shop_loc"], till["variant"])
    assert r.status_code == 409 and "Mug" in r.json()["detail"]  # staff see which product
    set_rate(client, staff, till["product"], "18")
    r = sale(client, staff, till["shop_loc"], till["variant"])
    assert r.status_code == 201, r.json()
    with tenant_context(tenant_a.tenant):
        o = Order.objects.get(channel=Order.Channel.POS)
        assert o.tax_total == Decimal("38.14") and o.invoice_number.endswith("/00001")


def test_tax_settings_are_per_store(client, shop, tenant_b) -> None:
    enable_gst(client, shop["staff"])
    from .test_phase4_builder import owner

    other = owner(client, slug="bravo")
    assert call(client, "get", "/settings/tax", other, slug="bravo").json()["gst_enabled"] is False
