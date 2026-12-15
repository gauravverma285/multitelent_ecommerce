"""Phase 11: guest checkout and access to guest orders through their secret link."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import re

import pytest
from django.core import mail

from apps.orders.models import Order
from apps.orders.services import hash_token
from core.tenant_context import tenant_context

from .test_phase5_catalog import call
from .test_phase8_orders import ADDRESS, customer, shop, store  # noqa: F401

pytestmark = pytest.mark.django_db
GUEST = "guest@example.com"


def allow_guests(client, staff, **extra):
    r = call(client, "patch", "/settings/checkout", staff, {"allow_guest_checkout": True, **extra})
    assert r.status_code == 200, r.json()
    return r.json()


def guest_cart(client, variant, qty=1):
    r = store(client, "post", "/cart/lines", None, {"variant": variant, "quantity": qty})
    assert r.status_code == 201, r.json()


def guest_checkout(client, method="razorpay", **extra):
    body = {"payment_method": method, "email": GUEST, "address": ADDRESS, **extra}
    return store(client, "post", "/checkout/guest", None, body)


def test_guest_checkout_is_off_by_default(client, shop) -> None:
    assert store(client, "get", "/checkout/options").json()["guest_checkout"] is False
    guest_cart(client, shop["variant"])
    r = guest_checkout(client)
    assert r.status_code == 403 and r.json()["code"] == "sign_in_required"


def test_guest_pays_online_and_opens_the_order_with_its_key(
    client, shop, tenant_a, settings
) -> None:
    allow_guests(client, shop["staff"])
    assert store(client, "get", "/checkout/options").json()["guest_checkout"] is True
    guest_cart(client, shop["variant"], 2)
    r = guest_checkout(client)
    assert r.status_code == 201, r.json()
    body = r.json()
    number, key = body["order"]["number"], body["guest_key"]
    assert body["order"]["email"] == GUEST and body["payment"]["amount"] == 55000
    with tenant_context(tenant_a.tenant):
        o = Order.objects.get(number=number)
        assert o.customer_id is None
        assert o.guest_token_hash == hash_token(key) and key not in o.guest_token_hash

    # The order opens only with the right key; a wrong or missing key looks like no order.
    q = f"/guest-orders/{number}"
    assert store(client, "get", q).status_code == 404
    assert store(client, "get", f"{q}?key=wrong").status_code == 404
    assert store(client, "get", f"{q}?key={key}").json()["status"] == "pending_payment"

    sim = store(client, "post", f"{q}/simulate-payment?key={key}").json()
    paid = store(client, "post", f"{q}/verify-payment?key={key}", None, sim)
    assert paid.status_code == 200 and paid.json()["payment_status"] == "paid"
    pdf = store(client, "get", f"{q}/invoice?key={key}")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    # Guests cannot cancel or return through the account endpoints.
    assert store(client, "post", f"/account/orders/{number}/cancel").status_code in (401, 403)


def test_emailed_link_has_its_own_key(
    client, shop, tenant_a, django_capture_on_commit_callbacks
) -> None:
    allow_guests(client, shop["staff"])
    guest_cart(client, shop["variant"])
    with django_capture_on_commit_callbacks(execute=True):
        r = guest_checkout(client)
    number, browser_key = r.json()["order"]["number"], r.json()["guest_key"]
    sent = [m for m in mail.outbox if number in m.subject]
    assert len(sent) == 1 and sent[0].to == [GUEST]
    link = re.search(rf"https?://\S+/order/{number}\?key=(\S+)", sent[0].body)
    assert link is not None
    email_key = link.group(1)
    assert email_key != browser_key  # created inside the email task, never queued
    for key in (email_key, browser_key):
        assert store(client, "get", f"/guest-orders/{number}?key={key}").status_code == 200


def test_guest_cod_limit_and_details_are_required(client, shop, tenant_a) -> None:
    staff = shop["staff"]
    allow_guests(client, staff)
    guest_cart(client, shop["variant"])
    r = guest_checkout(client, "cod")
    assert r.status_code == 409 and r.json()["code"] == "cod_guest_limit"
    allow_guests(client, staff, guest_cod_limit="500")
    r = guest_checkout(client, "cod", email="not-an-email")
    assert r.status_code == 400 and "email" in r.json()["fields"]
    no_phone = {k: v for k, v in ADDRESS.items() if k != "phone"}
    r = guest_checkout(client, "cod", address=no_phone)
    assert r.status_code == 400 and "address.phone" in r.json()["fields"]
    r = guest_checkout(client, "cod")
    assert r.status_code == 201, r.json()
    assert r.json()["order"]["status"] == "confirmed"


def test_customer_only_coupons_need_sign_in(client, shop) -> None:
    staff = shop["staff"]
    allow_guests(client, staff)
    r = call(
        client,
        "post",
        "/marketing/coupons",
        staff,
        {
            "name": "Welcome",
            "code": "FIRST",
            "kind": "percentage",
            "value": "10",
            "first_order_only": True,
        },
    )
    assert r.status_code == 201, r.json()
    guest_cart(client, shop["variant"])
    r = store(client, "post", "/cart/coupon", None, {"code": "FIRST"})
    assert r.status_code == 400 and r.json()["fields"]["code"] == ["Sign in to use this code."]
    r = guest_checkout(client)
    assert r.status_code == 201 and r.json()["order"]["discount_total"] == "0.00"


def test_guest_orders_are_rate_limited_per_email(client, shop, tenant_a) -> None:
    allow_guests(client, shop["staff"])
    with tenant_context(tenant_a.tenant):
        for i in range(5):
            Order.objects.create(
                number=f"ORD-{8000 + i}",
                email=GUEST.upper(),  # the limit ignores case
                status=Order.Status.CONFIRMED,
                payment_method="cod",
                payment_status="cod_pending",
                subtotal=10,
                total=10,
                shipping_address={},
                billing_address={},
            )
    guest_cart(client, shop["variant"])
    r = guest_checkout(client)
    assert r.status_code == 429 and r.json()["code"] == "too_many_orders"
    assert guest_checkout(client, email="someone.else@example.com").status_code == 201


def test_guest_orders_join_the_account_after_email_verification(
    client, shop, tenant_a, tenant_b, django_capture_on_commit_callbacks
) -> None:
    from .conftest import host
    from .test_auth_flows import PASSWORD, _token_from_mail

    allow_guests(client, shop["staff"])
    guest_cart(client, shop["variant"])
    number = guest_checkout(client).json()["order"]["number"]
    with tenant_context(tenant_b.tenant):  # same email at another store: never attached
        other = Order.objects.create(
            number="ORD-0999",
            email=GUEST,
            status=Order.Status.CONFIRMED,
            payment_method="cod",
            payment_status="cod_pending",
            subtotal=10,
            total=10,
            shipping_address={},
            billing_address={},
            guest_token_hash="x" * 64,
        )

    client.cookies.clear()
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(
            "/api/v1/store/auth/register",
            {"email": GUEST, "password": PASSWORD, "first_name": "Asha", "token_transport": "body"},
            format="json",
            HTTP_HOST=host("alpha"),
        )
    assert r.status_code == 201, r.json()
    access = r.json()["access_token"]
    # Not attached before the email is verified.
    assert store(client, "get", "/account/orders", access).json()["count"] == 0
    v = client.post(
        "/api/v1/store/auth/verify-email",
        {"token": _token_from_mail()},
        format="json",
        HTTP_HOST=host("alpha"),
    )
    assert v.status_code == 204
    orders = store(client, "get", "/account/orders", access).json()
    assert [o["number"] for o in orders["results"]] == [number]
    with tenant_context(tenant_b.tenant):
        assert Order.objects.get(pk=other.pk).customer_id is None
