"""Phase 12 step 7: seller notifications (push and email), preferences and idempotency."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.marketplace.models import LedgerEntry
from apps.notifications.models import PushLog
from core.tenant_context import tenant_context

from .test_phase5_catalog import call
from .test_phase8_orders import add, checkout, customer, shop, store  # noqa: F401
from .test_phase9_marketplace import application, market, onboard, seller_call, seller_product  # noqa: F401
from .test_phase11_push import FakeFcm, fcm  # noqa: F401

pytestmark = pytest.mark.django_db
PHONE = "seller-phone"


def to_seller(email="craft@example.com") -> list[str]:
    return [m.subject for m in mail.outbox if m.to == [email]]


def setup_seller(client, staff, tenant):
    seller = onboard(client, staff, tenant)
    r = seller_call(
        client, "post", "/devices", seller["token"], {"token": PHONE, "platform": "android"}
    )
    assert r.status_code == 204
    return seller


def buy(client, make_customer, tenant, variant, capture, email="buyer@example.com"):
    buyer = customer(client, make_customer, tenant, email=email)
    add(client, buyer, variant, 1)
    with capture(execute=True):
        order = checkout(client, buyer).json()["order"]
    return order


def test_seller_events_push_and_email_once(
    client, market, tenant_a, make_customer, fcm: FakeFcm, django_capture_on_commit_callbacks
) -> None:
    capture = django_capture_on_commit_callbacks
    staff = market["staff"]
    seller = setup_seller(client, staff, tenant_a)
    prefs = seller_call(client, "get", "/notifications", seller["token"]).json()
    assert prefs == {
        "seller_orders": True,
        "payouts": True,
        "products": True,
        "email_seller_orders": True,
        "email_payouts": True,
        "email_products": True,
    }
    mail.outbox.clear()

    # Product review.
    vase = seller_product(client, seller["token"])
    bowl = seller_product(client, seller["token"], name="Bowl")
    with capture(execute=True):
        call(client, "post", f"/marketplace/product-approvals/{vase['id']}/approve", staff)
        call(
            client,
            "post",
            f"/marketplace/product-approvals/{bowl['id']}/reject",
            staff,
            {"reason": "Photos are blurry"},
        )
    assert fcm.bodies(PHONE) == [
        "Vase is approved and can be sold.",
        "Bowl was not approved. Reason: Photos are blurry",
    ]
    assert to_seller() == ["Vase is approved", "Bowl was not approved"]
    assert "Photos are blurry" in mail.outbox[-1].body

    # New order: push and email with the items.
    order = buy(client, make_customer, tenant_a, vase["variants"][0]["id"], capture)
    number = f"{order['number']}-V1"
    assert fcm.bodies(PHONE)[-1] == f"New order {number} to accept."
    assert to_seller()[-1] == f"New order {number} to accept"
    assert "1 x Vase" in mail.outbox[-1].body

    # The store cancels it: the seller is told not to ship.
    with capture(execute=True):
        r = call(client, "post", f"/orders/{order['id']}/cancel", staff, {"reason": "Mistake"})
    assert r.status_code == 200, r.json()
    assert fcm.bodies(PHONE)[-1] == f"Order {number} was cancelled. Do not ship it."
    assert to_seller()[-1] == f"Order {number} was cancelled"

    # Payout.
    order = buy(client, make_customer, tenant_a, vase["variants"][0]["id"], capture, "b2@x.com")
    so = seller_call(client, "get", "/orders?status=pending", seller["token"]).json()["results"]
    sid = so[0]["id"]
    for step in ("accept", "pack"):
        seller_call(client, "post", f"/orders/{sid}/{step}", seller["token"])
    seller_call(client, "post", f"/orders/{sid}/dispatch", seller["token"], {"carrier": "DTDC"})
    r = call(client, "post", f"/orders/{order['id']}/status", staff, {"status": "delivered"})
    assert r.status_code == 200, r.json()
    with tenant_context(tenant_a.tenant):
        LedgerEntry.objects.filter(kind="earning").update(
            available_at=timezone.now() - timedelta(minutes=1)
        )
    with capture(execute=True):
        r = call(
            client,
            "post",
            "/marketplace/payouts",
            staff,
            {"seller": seller["id"], "amount": "100", "reference": "UTR9", "note": "December"},
        )
    assert r.status_code == 201, r.json()
    assert fcm.bodies(PHONE)[-1] == "Payout of 100.00 recorded (reference UTR9)."
    assert to_seller()[-1] == "Payout of 100.00 recorded"
    assert "UTR9" in mail.outbox[-1].body and "December" in mail.outbox[-1].body

    # Delivered emails are logged once each; sending again changes nothing.
    from apps.notifications.tasks import send_seller_email

    sent = len(mail.outbox)
    with tenant_context(tenant_a.tenant):
        log = PushLog.objects.get(key__startswith="mail:payout:")
        assert log.sent == 1 and str(log.user_id_ref) == seller["id"]
        again = send_seller_email.delay(
            tenant_id=str(tenant_a.tenant.pk),
            seller_id=seller["id"],
            category="payouts",
            key=log.key,
            subject="x",
            body="x",
        )
    assert again.get() is False and len(mail.outbox) == sent


def test_preferences_switch_push_and_email_separately(
    client, market, tenant_a, make_customer, fcm: FakeFcm, django_capture_on_commit_callbacks
) -> None:
    capture = django_capture_on_commit_callbacks
    staff = market["staff"]
    seller = setup_seller(client, staff, tenant_a)
    vase = seller_product(client, seller["token"])
    r = seller_call(
        client,
        "patch",
        "/notifications",
        seller["token"],
        {"products": False, "email_seller_orders": False},
    )
    assert r.status_code == 200
    assert r.json()["products"] is False and r.json()["email_products"] is True
    bad = seller_call(client, "patch", "/notifications", seller["token"], {"order_updates": False})
    assert bad.status_code == 200 and "order_updates" not in bad.json()  # customer setting
    mail.outbox.clear()

    with capture(execute=True):
        call(client, "post", f"/marketplace/product-approvals/{vase['id']}/approve", staff)
    assert fcm.bodies(PHONE) == []  # product pushes off
    assert to_seller() == ["Vase is approved"]  # product emails still on

    order = buy(client, make_customer, tenant_a, vase["variants"][0]["id"], capture)
    assert fcm.bodies(PHONE) == [f"New order {order['number']}-V1 to accept."]
    assert to_seller() == ["Vase is approved"]  # order emails off


def test_account_status_emails_always_go_out_and_stay_in_their_store(
    client, market, tenant_a, tenant_b, django_capture_on_commit_callbacks
) -> None:
    capture = django_capture_on_commit_callbacks
    staff = market["staff"]
    seller = onboard(client, staff, tenant_a)
    seller_call(client, "patch", "/notifications", seller["token"], {"email_products": False})
    mail.outbox.clear()

    with capture(execute=True):
        r = call(
            client,
            "post",
            f"/marketplace/sellers/{seller['id']}/suspend",
            staff,
            {"reason": "Late dispatches"},
        )
        assert r.status_code == 200, r.json()
        call(client, "post", f"/marketplace/sellers/{seller['id']}/reactivate", staff)
    assert to_seller() == [
        "Your seller account is suspended",
        "Your seller account is active again",
    ]
    assert "Late dispatches" in mail.outbox[0].body
    assert tenant_a.tenant.name in mail.outbox[0].body

    # An applicant who is turned down has no account yet: the email goes to the application.
    r = store(client, "post", "/sellers/apply", None, application("Clay Co", "clay@example.com"))
    assert r.status_code == 201, r.json()
    pending = call(client, "get", "/marketplace/sellers?status=pending", staff).json()["results"]
    sid = next(s["id"] for s in pending if s["email"] == "clay@example.com")
    with capture(execute=True):
        call(client, "post", f"/marketplace/sellers/{sid}/reject", staff, {"reason": "No GST"})
    assert to_seller("clay@example.com") == ["Your seller application was not approved"]

    with tenant_context(tenant_a.tenant):
        assert PushLog.objects.filter(key__startswith="mail:seller:").count() == 3
    with tenant_context(tenant_b.tenant):
        assert PushLog.objects.count() == 0
