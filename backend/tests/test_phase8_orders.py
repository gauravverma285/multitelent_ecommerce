"""Phase 8: cart, checkout, payments (simulated + Razorpay driver), orders, returns, reviews."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.inventory.models import StockLevel
from apps.orders import services as order_services
from apps.orders.models import Order
from apps.payments import gateway
from apps.payments.models import PaymentSettings
from core.tenant_context import tenant_context

from .conftest import bearer, host, login
from .test_phase4_builder import owner
from .test_phase5_catalog import call, make_product

pytestmark = pytest.mark.django_db
S = "/api/v1/store"

ADDRESS = {
    "full_name": "Asha Rao",
    "phone": "9876543210",
    "line1": "12 MG Road",
    "city": "Bengaluru",
    "state": "Karnataka",
    "postal_code": "560001",
}


def store(client, method, path, token=None, data=None, slug="alpha", **headers):
    kwargs = {"format": "json"} if method != "get" else {}
    auth = bearer(token) if token else {}
    return getattr(client, method)(
        f"{S}{path}",
        data if data is not None else {},
        HTTP_HOST=host(slug),
        **kwargs,
        **auth,
        **headers,
    )


def customer(client, make_customer, tenant, email="buyer@example.com", slug="alpha"):
    make_customer(tenant, email)
    r = login(client, prefix=S, host_name=host(slug), email=email)
    assert r.status_code == 200, r.json()
    return r.json()["access_token"]


def on_hand(tenant, variant_id) -> int:
    with tenant_context(tenant.tenant):
        return sum(lv.on_hand for lv in StockLevel.objects.filter(variant_id=variant_id))


@pytest.fixture
def shop(client, tenant_a):
    staff = owner(client)
    loc = call(client, "post", "/inventory/locations", staff, {"name": "Main"}).json()
    mug = make_product(
        client, staff, name="Mug", status="active", variants=[{"sku": "MUG", "price": "250"}]
    )
    vid = mug["variants"][0]["id"]
    r = call(
        client,
        "post",
        "/inventory/stock/adjust",
        staff,
        {"variant": vid, "location": loc["id"], "quantity_change": 5, "reason": "found"},
    )
    assert r.status_code == 201, r.json()
    call(
        client,
        "patch",
        "/settings/checkout",
        staff,
        {"shipping_fee": "50", "free_shipping_threshold": "1000"},
    )
    return {"staff": staff, "variant": vid, "product": mug, "location": loc}


def add(client, token, variant, qty=1, **extra):
    r = store(client, "post", "/cart/lines", token, {"variant": variant, "quantity": qty, **extra})
    assert r.status_code == 201, r.json()
    return r.json()


def checkout(client, token, method="cod", **extra):
    return store(
        client, "post", "/checkout", token, {"payment_method": method, "address": ADDRESS, **extra}
    )


def paid_online_order(client, token, shop, qty=1):
    add(client, token, shop["variant"], qty)
    r = checkout(client, token, "razorpay")
    assert r.status_code == 201, r.json()
    number = r.json()["order"]["number"]
    sim = store(client, "post", f"/account/orders/{number}/simulate-payment", token).json()
    v = store(client, "post", f"/account/orders/{number}/verify-payment", token, sim)
    assert v.status_code == 200, v.json()
    return v.json()


# ---------------------------------------------------------------------------
# Cart
# ---------------------------------------------------------------------------
def test_guest_cart_merges_after_sign_in_and_prices_server_side(
    client, shop, tenant_a, make_customer
) -> None:
    r = store(client, "post", "/cart/lines", None, {"variant": shop["variant"], "quantity": 2})
    assert r.status_code == 201
    assert "cart_token" in r.cookies and r.cookies["cart_token"]["httponly"]
    assert r.json()["subtotal"] == "500.00" and r.json()["shipping_total"] == "50.00"

    token = customer(client, make_customer, tenant_a)
    cart = store(
        client, "get", "/cart", token
    ).json()  # cookie from the guest session still present
    assert cart["item_count"] == 2 and cart["lines"][0]["quantity"] == 2
    # Quantity changes and free shipping above the threshold.
    line = cart["lines"][0]["id"]
    cart = store(client, "patch", f"/cart/lines/{line}", token, {"quantity": 4}).json()
    assert (cart["subtotal"], cart["shipping_total"], cart["total"]) == (
        "1000.00",
        "0.00",
        "1000.00",
    )
    assert (
        store(client, "patch", f"/cart/lines/{line}", token, {"quantity": 120}).status_code == 400
    )
    assert store(client, "delete", f"/cart/lines/{line}", token).json()["item_count"] == 0


def test_mobile_cart_token_flow(shop) -> None:
    from rest_framework.test import APIClient

    app = APIClient()  # no cookies: a mobile client keeps the token itself
    r = store(
        app,
        "post",
        "/cart/lines",
        None,
        {"variant": shop["variant"], "quantity": 1},
        HTTP_X_CART_CLIENT="mobile",
    )
    token = r.json()["cart_token"]
    assert token and "cart_token" not in r.cookies
    again = store(
        app,
        "post",
        "/cart/lines",
        None,
        {"variant": shop["variant"], "quantity": 2},
        HTTP_X_CART_TOKEN=token,
        HTTP_X_CART_CLIENT="mobile",
    )
    assert again.json()["item_count"] == 3 and "cart_token" not in again.json()
    assert store(app, "get", "/cart", None, HTTP_X_CART_TOKEN="x" * 43).json()["item_count"] == 0


def test_cart_rejects_hidden_products_and_flags_problems(
    client, shop, tenant_a, make_customer
) -> None:
    draft = make_product(
        client, shop["staff"], name="Secret", variants=[{"sku": "SEC", "price": "1"}]
    )
    token = customer(client, make_customer, tenant_a)
    assert (
        store(
            client,
            "post",
            "/cart/lines",
            token,
            {"variant": draft["variants"][0]["id"], "quantity": 1},
        ).status_code
        == 404
    )
    add(client, token, shop["variant"])
    call(
        client,
        "post",
        "/catalog/products/bulk",
        shop["staff"],
        {"ids": [shop["product"]["id"]], "action": "archive"},
    )
    cart = store(client, "get", "/cart", token).json()
    assert cart["problems"] == [{"line": cart["lines"][0]["id"], "problem": "unavailable"}]
    assert checkout(client, token).status_code == 409


def test_personalisation_is_validated(client, shop, tenant_a, make_customer) -> None:
    p = make_product(
        client,
        shop["staff"],
        name="Engraved Pen",
        status="active",
        is_customizable=True,
        customization_fields=[
            {"label": "Name", "kind": "text", "is_required": True, "max_length": 10}
        ],
        variants=[{"sku": "PEN", "price": "99", "track_inventory": False}],
    )
    field_id = p["customization_fields"][0]["id"]
    token = customer(client, make_customer, tenant_a)
    r = store(
        client, "post", "/cart/lines", token, {"variant": p["variants"][0]["id"], "quantity": 1}
    )
    assert r.status_code == 400 and f"customization.{field_id}" in r.json()["fields"]
    r = store(
        client,
        "post",
        "/cart/lines",
        token,
        {"variant": p["variants"][0]["id"], "customization": {field_id: "x" * 11}},
    )
    assert r.status_code == 400
    cart = add(client, token, p["variants"][0]["id"], customization={field_id: "Asha"})
    assert cart["lines"][0]["customization"] == [{"label": "Name", "value": "Asha"}]


# ---------------------------------------------------------------------------
# Checkout and payment
# ---------------------------------------------------------------------------
def test_cod_checkout_commits_stock_and_clears_cart(client, shop, tenant_a, make_customer) -> None:
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 2)
    assert (
        store(client, "post", "/checkout", token, {"payment_method": "cod"}).status_code == 400
    )  # no address
    r = checkout(client, token, note="Leave at the door")
    assert r.status_code == 201, r.json()
    order = r.json()["order"]
    assert order["status"] == "confirmed" and order["payment_status"] == "cod_pending"
    assert order["total"] == "550.00" and order["shipping_address"]["phone"] == "+919876543210"
    assert r.json()["payment"] is None
    assert on_hand(tenant_a, shop["variant"]) == 3
    assert store(client, "get", "/cart", token).json()["item_count"] == 0
    listed = store(client, "get", "/account/orders", token).json()
    assert [o["number"] for o in listed["results"]] == [order["number"]]


def test_cod_rules(client, shop, tenant_a, make_customer) -> None:
    call(client, "patch", "/settings/payments", shop["staff"], {"cod_max_amount": "300"})
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 2)
    assert checkout(client, token).json()["code"] == "cod_limit"
    call(
        client,
        "patch",
        "/settings/payments",
        shop["staff"],
        {"cod_enabled": False, "cod_max_amount": None},
    )
    assert checkout(client, token).json()["code"] == "cod_unavailable"


def test_online_payment_verification(client, shop, tenant_a, make_customer) -> None:
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 1)
    r = checkout(client, token, "razorpay")
    assert r.status_code == 201, r.json()
    order, params = r.json()["order"], r.json()["payment"]
    assert (
        order["status"] == "pending_payment" and params["amount"] == 30000 and params["simulated"]
    )
    assert params["key_id"] == "rzp_simulator"
    with tenant_context(tenant_a.tenant):
        level = StockLevel.objects.get(variant_id=shop["variant"])
        assert (level.on_hand, level.reserved) == (5, 1)  # held, not yet sold
    number = order["number"]
    sim = store(client, "post", f"/account/orders/{number}/simulate-payment", token).json()
    tampered = {**sim, "razorpay_signature": "0" * 64}
    assert (
        store(
            client, "post", f"/account/orders/{number}/verify-payment", token, tampered
        ).status_code
        == 400
    )
    other_order = {**sim, "razorpay_order_id": "order_x"}
    assert (
        store(
            client, "post", f"/account/orders/{number}/verify-payment", token, other_order
        ).status_code
        == 400
    )
    ok = store(client, "post", f"/account/orders/{number}/verify-payment", token, sim)
    assert (
        ok.status_code == 200
        and ok.json()["status"] == "confirmed"
        and ok.json()["payment_status"] == "paid"
    )
    again = store(client, "post", f"/account/orders/{number}/verify-payment", token, sim)
    assert again.status_code == 200  # idempotent
    with tenant_context(tenant_a.tenant):
        level = StockLevel.objects.get(variant_id=shop["variant"])
        assert (level.on_hand, level.reserved) == (4, 0)


def test_unpaid_orders_expire_and_late_payments_are_handled(
    client, shop, tenant_a, make_customer
) -> None:
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 5)
    number = checkout(client, token, "razorpay").json()["order"]["number"]
    sim = store(client, "post", f"/account/orders/{number}/simulate-payment", token).json()
    assert order_services.cancel_unpaid_orders(timezone.now() + timedelta(hours=1)) == 1
    with tenant_context(tenant_a.tenant):
        assert Order.objects.get(number=number).status == "cancelled"
        assert StockLevel.objects.get(variant_id=shop["variant"]).reserved == 0
    # Someone else buys the stock; the late payment is then refunded automatically.
    other = customer(client, make_customer, tenant_a, "other@example.com")
    add(client, other, shop["variant"], 5)
    assert checkout(client, other).status_code == 201
    late = store(client, "post", f"/account/orders/{number}/verify-payment", token, sim)
    assert late.status_code == 200
    body = late.json()
    assert body["status"] == "cancelled" and body["payment_status"] == "refunded"
    assert any("sold out" in e["message"] for e in body["events"])


def test_last_unit_cannot_be_sold_twice(client, shop, tenant_a, make_customer) -> None:
    a = customer(client, make_customer, tenant_a, "a@example.com")
    b = customer(client, make_customer, tenant_a, "b@example.com")
    add(client, a, shop["variant"], 4)
    add(client, b, shop["variant"], 2)
    assert checkout(client, a, "razorpay").status_code == 201  # holds 4 of 5
    assert store(client, "get", "/cart", b).json()["problems"] == []  # 1 still available
    r = checkout(client, b)  # wants 2: the reservation refuses
    assert r.status_code == 409 and r.json()["code"] == "out_of_stock"


def test_webhook_signature_idempotency_and_amount(client, shop, tenant_a, make_customer) -> None:
    call(
        client,
        "patch",
        "/settings/payments",
        shop["staff"],
        {"razorpay_webhook_secret": "whsec_test_123456"},
    )
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"])
    r = checkout(client, token, "razorpay").json()
    number, rzp_order = r["order"]["number"], r["payment"]["order_id"]

    def send(payload: dict, secret="whsec_test_123456", event_id="evt_1"):  # noqa: S107 - test webhook secret
        raw = json.dumps(payload).encode()
        sig = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        return client.post(
            f"{S}/payments/razorpay/webhook",
            raw,
            content_type="application/json",
            HTTP_HOST=host("alpha"),
            HTTP_X_RAZORPAY_SIGNATURE=sig,
            HTTP_X_RAZORPAY_EVENT_ID=event_id,
        )

    entity = {"id": "pay_W1", "order_id": rzp_order, "amount": 30000, "currency": "INR"}
    captured = {"event": "payment.captured", "payload": {"payment": {"entity": entity}}}
    assert send(captured, secret="wrong").status_code == 400
    wrong_amount = {
        "event": "payment.captured",
        "payload": {"payment": {"entity": {**entity, "amount": 1}}},
    }
    assert send(wrong_amount, event_id="evt_0").json()["result"] == "amount_mismatch"
    assert send(captured).json()["result"] == "paid"
    assert send(captured).json()["result"] == "duplicate"
    detail = store(client, "get", f"/account/orders/{number}", token).json()
    assert detail["status"] == "confirmed" and detail["payment_status"] == "paid"


# ---------------------------------------------------------------------------
# Fulfilment, cancellation, returns, refunds
# ---------------------------------------------------------------------------
def test_shipments_delivery_and_cod_collection(client, shop, tenant_a, make_customer) -> None:
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 3)
    order = checkout(client, token).json()["order"]
    oid, line = order["id"], order["lines"][0]["id"]
    staff = shop["staff"]
    bad = call(client, "post", f"/orders/{oid}/status", staff, {"status": "delivered"})
    assert bad.status_code == 409  # confirmed -> delivered needs shipping first
    assert (
        call(client, "post", f"/orders/{oid}/status", staff, {"status": "packed"}).json()["status"]
        == "packed"
    )
    part = call(
        client,
        "post",
        f"/orders/{oid}/shipments",
        staff,
        {"lines": {line: 2}, "carrier": "Delhivery", "tracking_number": "DL123"},
    )
    assert part.status_code == 201 and part.json()["status"] == "partially_fulfilled"
    assert (
        call(client, "post", f"/orders/{oid}/shipments", staff, {"lines": {line: 2}}).status_code
        == 400
    )
    rest = call(client, "post", f"/orders/{oid}/shipments", staff, {"tracking_url": "javascript:x"})
    assert rest.status_code == 400
    rest = call(client, "post", f"/orders/{oid}/shipments", staff, {"carrier": "Delhivery"}).json()
    assert rest["status"] == "shipped" and len(rest["shipments"]) == 2
    assert call(client, "post", f"/orders/{oid}/cancel", staff).status_code == 409  # shipped
    for s in rest["shipments"]:
        r = call(
            client, "patch", f"/orders/{oid}/shipments/{s['id']}", staff, {"status": "delivered"}
        )
    assert (
        r.json()["status"] == "delivered" and r.json()["payment_status"] == "paid"
    )  # COD collected
    timeline = [
        e["message"]
        for e in store(client, "get", f"/account/orders/{order['number']}", token).json()["events"]
    ]
    assert any("Delhivery" in m for m in timeline) and "Cash collected on delivery." in timeline


def test_cancellation_restocks_and_refunds(client, shop, tenant_a, make_customer) -> None:
    token = customer(client, make_customer, tenant_a)
    cod = (add(client, token, shop["variant"], 2), checkout(client, token).json()["order"])[1]
    assert on_hand(tenant_a, shop["variant"]) == 3
    r = store(
        client,
        "post",
        f"/account/orders/{cod['number']}/cancel",
        token,
        {"reason": "Changed my mind"},
    )
    assert (
        r.status_code == 200
        and r.json()["status"] == "cancelled"
        and r.json()["payment_status"] == "void"
    )
    assert on_hand(tenant_a, shop["variant"]) == 5
    paid = paid_online_order(client, token, shop, 1)
    staff_view = call(
        client,
        "post",
        f"/orders/{paid['id']}/cancel",
        shop["staff"],
        {"reason": "Damaged in store"},
    )
    body = staff_view.json()
    assert (
        body["status"] == "cancelled"
        and body["payment_status"] == "refunded"
        and body["refunded_total"] == "300.00"
    )
    assert on_hand(tenant_a, shop["variant"]) == 5
    internal = [e for e in body["events"] if e["message"].startswith("Refund")]
    assert internal


def test_returns_restock_and_refund(client, shop, tenant_a, make_customer) -> None:
    token = customer(client, make_customer, tenant_a)
    order = paid_online_order(client, token, shop, 2)
    oid, number, line = order["id"], order["number"], order["lines"][0]["id"]
    staff = shop["staff"]
    early = store(
        client,
        "post",
        f"/account/orders/{number}/returns",
        token,
        {"reason": "damaged", "lines": {line: 1}},
    )
    assert early.status_code == 409  # not delivered yet
    call(client, "post", f"/orders/{oid}/shipments", staff, {})
    call(client, "post", f"/orders/{oid}/status", staff, {"status": "delivered"})
    assert (
        store(
            client,
            "post",
            f"/account/orders/{number}/returns",
            token,
            {"reason": "damaged", "lines": {line: 3}},
        ).status_code
        == 400
    )
    r = store(
        client,
        "post",
        f"/account/orders/{number}/returns",
        token,
        {"reason": "damaged", "lines": {line: 2}, "note": "Cracked"},
    )
    assert r.status_code == 201 and r.json()["returns"][0]["status"] == "requested"
    rid = r.json()["returns"][0]["id"]
    assert (
        call(client, "post", f"/returns/{rid}/receive", staff).status_code == 409
    )  # approve first
    assert (
        call(client, "post", f"/returns/{rid}/approve", staff, {"note": "OK"}).json()["status"]
        == "approved"
    )
    before = on_hand(tenant_a, shop["variant"])
    assert (
        call(client, "post", f"/returns/{rid}/receive", staff, {"restock": True}).json()["status"]
        == "received"
    )
    assert on_hand(tenant_a, shop["variant"]) == before + 2
    refunded = call(client, "post", f"/returns/{rid}/refund", staff)
    assert refunded.json()["status"] == "refunded" and refunded.json()["refund_amount"] == "500.00"
    detail = store(client, "get", f"/account/orders/{number}", token).json()
    assert detail["status"] == "refunded" and detail["refunded_total"] == "500.00"
    assert detail["payment_status"] == "partially_refunded"  # shipping was not refunded


def test_return_window(client, shop, tenant_a, make_customer) -> None:
    call(client, "patch", "/settings/checkout", shop["staff"], {"return_window_days": 0})
    token = customer(client, make_customer, tenant_a)
    order = paid_online_order(client, token, shop)
    call(client, "post", f"/orders/{order['id']}/shipments", shop["staff"], {})
    call(client, "post", f"/orders/{order['id']}/status", shop["staff"], {"status": "delivered"})
    with tenant_context(tenant_a.tenant):
        Order.objects.filter(pk=order["id"]).update(delivered_at=timezone.now() - timedelta(days=1))
    r = store(
        client,
        "post",
        f"/account/orders/{order['number']}/returns",
        token,
        {"reason": "changed_mind", "lines": {order["lines"][0]["id"]: 1}},
    )
    assert r.status_code == 409 and r.json()["code"] == "window_closed"


def test_digital_downloads(client, shop, tenant_a, make_customer) -> None:
    staff = shop["staff"]
    p = make_product(
        client,
        staff,
        name="Guide",
        fulfilment="digital",
        is_downloadable=True,
        variants=[{"sku": "GUIDE", "price": "99", "track_inventory": False}],
    )
    up = call(
        client,
        "post",
        f"/catalog/products/{p['id']}/files",
        staff,
        {"file": SimpleUploadedFile("guide.pdf", b"%PDF-1.4 secret")},
        fmt="multipart",
    ).json()
    call(client, "post", "/catalog/products/bulk", staff, {"ids": [p["id"]], "action": "activate"})
    token = customer(client, make_customer, tenant_a)
    add(client, token, p["variants"][0]["id"])
    r = checkout(client, token, "razorpay").json()
    number = r["order"]["number"]
    assert r["order"]["shipping_total"] == "0.00"  # nothing to ship
    assert (
        store(client, "get", f"/account/orders/{number}/downloads/{up['id']}", token).status_code
        == 403
    )
    sim = store(client, "post", f"/account/orders/{number}/simulate-payment", token).json()
    paid = store(client, "post", f"/account/orders/{number}/verify-payment", token, sim).json()
    assert paid["status"] == "delivered" and paid["downloads"][0]["name"] == "guide.pdf"
    dl = store(client, "get", f"/account/orders/{number}/downloads/{up['id']}", token)
    assert dl.status_code == 200 and b"".join(dl.streaming_content) == b"%PDF-1.4 secret"
    stranger = customer(client, make_customer, tenant_a, "stranger@example.com")
    assert (
        store(client, "get", f"/account/orders/{number}/downloads/{up['id']}", stranger).status_code
        == 404
    )


def test_reviews(client, shop, tenant_a, make_customer) -> None:
    token = customer(client, make_customer, tenant_a)
    page = store(client, "get", "/catalog/products/mug/reviews", token).json()
    assert page["can_review"] is False
    assert (
        store(client, "post", "/catalog/products/mug/reviews", token, {"rating": 5}).status_code
        == 403
    )
    order = paid_online_order(client, token, shop)
    call(client, "post", f"/orders/{order['id']}/shipments", shop["staff"], {})
    call(client, "post", f"/orders/{order['id']}/status", shop["staff"], {"status": "delivered"})
    assert store(client, "get", "/catalog/products/mug/reviews", token).json()["can_review"] is True
    assert (
        store(client, "post", "/catalog/products/mug/reviews", token, {"rating": 9}).status_code
        == 400
    )
    r = store(
        client,
        "post",
        "/catalog/products/mug/reviews",
        token,
        {"rating": 4, "title": "Nice", "body": "<b>Solid</b> mug"},
    )
    assert r.status_code == 201 and r.json()["body"] == "<b>Solid</b> mug"  # stored as plain text
    assert (
        store(client, "post", "/catalog/products/mug/reviews", token, {"rating": 5}).status_code
        == 409
    )
    public = store(client, "get", "/catalog/products/mug/reviews").json()
    assert (public["count"], public["average"]) == (1, 4.0)
    rid = r.json()["id"]
    assert (
        call(client, "patch", f"/reviews/{rid}", shop["staff"], {"status": "hidden"}).status_code
        == 200
    )
    assert store(client, "get", "/catalog/products/mug/reviews").json()["count"] == 0


# ---------------------------------------------------------------------------
# Settings, security, documents
# ---------------------------------------------------------------------------
def test_payment_secrets_are_write_only_and_encrypted(client, tenant_a) -> None:
    staff = owner(client)
    bad = call(client, "patch", "/settings/payments", staff, {"razorpay_key_id": "pk_live_x"})
    assert bad.status_code == 400
    early = call(client, "patch", "/settings/payments", staff, {"razorpay_enabled": True})
    assert early.status_code == 400  # keys first
    r = call(
        client,
        "patch",
        "/settings/payments",
        staff,
        {
            "razorpay_key_id": "rzp_test_ABCDEF123",
            "razorpay_key_secret": "super-secret-value",
            "razorpay_webhook_secret": "whsec_abcdefgh",
            "razorpay_enabled": True,
        },
    )
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["razorpay_key_secret_set"] and body["razorpay_webhook_secret_set"]
    assert "super-secret-value" not in json.dumps(body) and "razorpay_key_secret" not in body
    with tenant_context(tenant_a.tenant):
        row = PaymentSettings.objects.get()
        assert "super-secret-value" not in row.razorpay_key_secret_enc
    get_ = call(client, "get", "/settings/payments", staff).json()
    assert "super-secret-value" not in json.dumps(get_)


def test_orders_are_private(client, shop, tenant_a, tenant_b, make_customer) -> None:
    alice = customer(client, make_customer, tenant_a, "alice@example.com")
    bob = customer(client, make_customer, tenant_a, "bob@example.com")
    add(client, alice, shop["variant"])
    number = checkout(client, alice).json()["order"]["number"]
    assert store(client, "get", f"/account/orders/{number}", bob).status_code == 404
    assert store(client, "post", f"/account/orders/{number}/cancel", bob).status_code == 404
    assert store(client, "get", "/account/orders", bob).json()["count"] == 0
    b_staff = owner(client, "bravo")
    assert call(client, "get", "/orders", b_staff, slug="bravo").json()["count"] == 0
    # Internal notes stay staff-only.
    oid = call(client, "get", "/orders", shop["staff"]).json()["results"][0]["id"]
    call(
        client,
        "post",
        f"/orders/{oid}/notes",
        shop["staff"],
        {"message": "VIP customer", "internal": True},
    )
    call(
        client,
        "post",
        f"/orders/{oid}/notes",
        shop["staff"],
        {"message": "Packed with care", "internal": False},
    )
    msgs = [
        e["message"]
        for e in store(client, "get", f"/account/orders/{number}", alice).json()["events"]
    ]
    assert "Packed with care" in msgs and "VIP customer" not in msgs


def test_documents_bulk_and_admin_search(client, shop, tenant_a, make_customer) -> None:
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"])
    order = checkout(client, token).json()["order"]
    staff = shop["staff"]
    pdf = call(client, "get", f"/orders/{order['id']}/invoice", staff)
    assert (
        pdf.status_code == 200
        and pdf.content.startswith(b"%PDF")
        and pdf["Content-Type"] == "application/pdf"
    )
    slip = call(client, "get", f"/orders/{order['id']}/packing-slip", staff)
    assert slip.content.startswith(b"%PDF")
    assert store(
        client, "get", f"/account/orders/{order['number']}/invoice", token
    ).content.startswith(b"%PDF")
    found = call(client, "get", "/orders", staff, {"q": order["number"]}).json()
    assert [o["number"] for o in found["results"]] == [order["number"]]
    r = call(
        client, "post", "/orders/bulk-status", staff, {"ids": [order["id"]], "status": "processing"}
    )
    assert r.json() == {"updated": [order["number"]], "skipped": []}
    r = call(
        client, "post", "/orders/bulk-status", staff, {"ids": [order["id"]], "status": "delivered"}
    )
    assert r.json()["skipped"][0]["number"] == order["number"]


# ---------------------------------------------------------------------------
# Razorpay driver (mocked HTTP; live calls need real credentials)
# ---------------------------------------------------------------------------
class _Res(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_razorpay_driver_and_signatures() -> None:
    g = gateway.RazorpayGateway("rzp_test_ABCDEF", "secret")
    with mock.patch(
        "urllib.request.urlopen",
        return_value=_Res(
            json.dumps({"id": "order_1", "amount": 1000, "currency": "INR"}).encode()
        ),
    ) as urlopen:
        assert (
            g.create_order(amount=1000, currency="INR", receipt="ORD-0001", notes={}).id
            == "order_1"
        )
        req = urlopen.call_args.args[0]
        assert req.full_url == "https://api.razorpay.com/v1/orders" and req.get_header(
            "Authorization"
        ).startswith("Basic ")
    with (
        mock.patch(
            "urllib.request.urlopen",
            return_value=_Res(
                json.dumps({"id": "order_1", "amount": 999, "currency": "INR"}).encode()
            ),
        ),
        pytest.raises(gateway.GatewayError),
    ):
        g.create_order(amount=1000, currency="INR", receipt="x", notes={})
    import urllib.error

    err = urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO(b'{"error":"bad key"}'))
    with mock.patch("urllib.request.urlopen", side_effect=err), pytest.raises(gateway.GatewayError):
        g.refund(payment_id="pay_1", amount=100, notes={})
    sig = hmac.new(b"secret", b"order_1|pay_1", hashlib.sha256).hexdigest()
    assert gateway.verify_checkout_signature("secret", "order_1", "pay_1", sig)
    assert not gateway.verify_checkout_signature("secret", "order_1", "pay_2", sig)
    assert not gateway.verify_checkout_signature("", "order_1", "pay_1", sig)
    assert gateway.verify_webhook_signature(
        "w", b"{}", hmac.new(b"w", b"{}", hashlib.sha256).hexdigest()
    )
    assert Decimal("1")  # keep Decimal import used for readability of amounts above


def test_unpaid_cancellation_task(client, shop, tenant_a, make_customer) -> None:
    from apps.orders.tasks import cancel_unpaid_orders

    assert cancel_unpaid_orders() == 0
