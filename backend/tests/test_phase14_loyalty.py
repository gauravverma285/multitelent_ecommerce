"""Phase 14 step 1: loyalty points (earning, return window, refunds, expiry, adjustments)."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import re
import threading
from datetime import timedelta

import pytest
from django.core import mail
from django.db import connection
from django.utils import timezone

from apps.loyalty import services
from apps.loyalty.models import LoyaltyAccount, PointsEntry
from core.tenant_context import tenant_context

from .conftest import PASSWORD, bearer, host, login
from .test_phase5_catalog import call
from .test_phase8_orders import add, checkout, customer, shop, store  # noqa: F401
from .test_phase11_guest import allow_guests, guest_cart, guest_checkout
from .test_phase13_couriers import enable

pytestmark = pytest.mark.django_db
S = "/api/v1/store"


def on(client, staff, tenant, make_plan, **settings):
    enable(tenant, make_plan, modules=("loyalty",), name="loyalty")
    body = {"points_per_100": "2", "first_order_bonus": 0, **settings}
    r = call(client, "patch", "/loyalty/settings", staff, body)
    assert r.status_code == 200, r.json()
    return r.json()


def deliver(client, staff, oid) -> dict:
    assert (
        call(client, "post", f"/orders/{oid}/status", staff, {"status": "packed"}).status_code
        == 200
    )
    r = call(client, "post", f"/orders/{oid}/shipments", staff, {"carrier": "Hand"})
    assert r.status_code in (200, 201), r.json()
    body = r.json()
    for s in body["shipments"]:
        r = call(
            client, "patch", f"/orders/{oid}/shipments/{s['id']}", staff, {"status": "delivered"}
        )
        assert r.status_code == 200, r.json()
        body = r.json()
    assert body["status"] == "delivered", body
    return body


def order(client, token, shop, qty=2) -> str:
    add(client, token, shop["variant"], qty)
    r = checkout(client, token)
    assert r.status_code == 201, r.json()
    return r.json()["order"]["id"]


def account(tenant, email="buyer@example.com") -> LoyaltyAccount:
    with tenant_context(tenant.tenant):
        return LoyaltyAccount.objects.get(customer__email=email)


def release(tenant, days=0) -> int:
    with tenant_context(tenant.tenant):
        return services.release_due(timezone.now() + timedelta(days=days))


def test_module_gate_and_settings(client, shop, tenant_a, make_plan) -> None:
    staff = shop["staff"]
    assert call(client, "get", "/loyalty/settings", staff).status_code == 403
    r = store(client, "get", "/loyalty")
    assert r.status_code == 200 and r.json() == {
        "enabled": False,
        "program": None,
        "account": None,
        "entries": [],
    }
    enable(tenant_a, make_plan, modules=("loyalty",), name="loyalty")
    r = call(client, "get", "/loyalty/settings", staff)
    assert r.status_code == 200
    assert r.json()["points_per_100"] == "1.00" and r.json()["expiry_months"] == 12
    bad = call(
        client,
        "patch",
        "/loyalty/settings",
        staff,
        {"point_value": "0", "max_redeem_percent": 120, "expiry_months": "x"},
    )
    assert bad.status_code == 400
    assert set(bad.json()["fields"]) >= {"point_value", "max_redeem_percent", "expiry_months"}
    ok = call(
        client,
        "patch",
        "/loyalty/settings",
        staff,
        {"points_per_100": "2.5", "first_order_bonus": 50, "point_value": "0.50"},
    )
    assert ok.status_code == 200 and ok.json()["points_per_100"] == "2.50"
    public = store(client, "get", "/loyalty").json()
    assert public["enabled"] is True and public["program"]["point_value"] == "0.50"
    assert public["account"] is None  # not signed in


def test_points_wait_for_the_return_window(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    staff = shop["staff"]
    on(client, staff, tenant_a, make_plan, first_order_bonus=50)
    call(client, "patch", "/settings/checkout", staff, {"return_window_days": 7})
    token = customer(client, make_customer, tenant_a)
    oid = order(client, token, shop)  # 2 x 250 + 50 shipping
    deliver(client, staff, oid)
    acc = account(tenant_a)
    # 500 paid for items x 2 per 100 = 10, plus the first-order bonus; shipping earns nothing.
    assert (acc.balance, acc.pending) == (0, 60)
    mine = store(client, "get", "/loyalty", token).json()
    assert mine["account"]["pending"] == 60 and mine["account"]["balance"] == 0
    kinds = {(e["kind"], e["status"], e["points"]) for e in mine["entries"]}
    assert kinds == {("earn", "pending", 10), ("bonus", "pending", 50)}

    assert release(tenant_a, days=6) == 0  # still inside the window
    assert release(tenant_a, days=8) == 60
    acc = account(tenant_a)
    assert (acc.balance, acc.pending) == (60, 0)
    with tenant_context(tenant_a.tenant):
        lots = PointsEntry.objects.filter(account=acc, status="posted")
        assert all(lot.remaining == lot.points and lot.expires_at for lot in lots)
    summary = store(client, "get", "/loyalty", token).json()["account"]
    assert summary["balance"] == 60 and summary["value"] == "60.00"

    # A second order earns points but no second bonus.
    oid2 = order(client, token, shop, qty=1)
    deliver(client, staff, oid2)
    assert account(tenant_a).pending == 5


def test_refunds_shrink_or_take_back_points(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    staff = shop["staff"]
    on(client, staff, tenant_a, make_plan, first_order_bonus=20)
    call(client, "patch", "/settings/checkout", staff, {"return_window_days": 7})
    token = customer(client, make_customer, tenant_a)
    oid = order(client, token, shop)
    deliver(client, staff, oid)
    assert account(tenant_a).pending == 30
    # Refund 250 of 550 before the window ends: 300 kept, items share 272.72 -> 5 points.
    r = call(
        client, "post", f"/orders/{oid}/refund", staff, {"amount": "250", "reason": "goodwill"}
    )
    assert r.status_code == 200, r.json()
    acc = account(tenant_a)
    assert acc.pending == 25  # bonus stays while part of the order is kept
    release(tenant_a, days=8)
    assert account(tenant_a).balance == 25

    # Spend some, then refund the rest: everything left of this order is taken back, never
    # below zero; the shortfall is noted.
    with tenant_context(tenant_a.tenant):
        from apps.accounts.models import User

        buyer = User.objects.get(email="buyer@example.com", principal_type="customer")
        services.adjust(staff_user(tenant_a), buyer, -20, "Spent in shop")
    assert account(tenant_a).balance == 5
    r = call(client, "post", f"/orders/{oid}/refund", staff, {"amount": "300", "reason": "return"})
    assert r.status_code == 200, r.json()
    acc = account(tenant_a)
    assert acc.balance == 0
    with tenant_context(tenant_a.tenant):
        rev = list(PointsEntry.objects.filter(account=acc, kind="reverse").order_by("created_at"))
    assert sum(e.points for e in rev) == -5
    assert any("already spent" in e.note for e in rev)
    # Refunding again (nothing left) changes nothing.
    assert call(client, "post", f"/orders/{oid}/refund", staff, {"amount": "1"}).status_code == 409


def staff_user(tenant):
    from apps.accounts.models import User

    with tenant_context(tenant.tenant):
        return User.objects.get(
            email=f"owner@{tenant.tenant.slug}.test", principal_type="tenant_staff"
        )


def test_guest_orders_earn_nothing(client, shop, tenant_a, make_plan) -> None:
    staff = shop["staff"]
    on(client, staff, tenant_a, make_plan)
    allow_guests(client, staff, guest_cod_limit="1000")
    guest_cart(client, shop["variant"])
    r = guest_checkout(client, "cod")
    assert r.status_code == 201, r.json()
    deliver(client, staff, r.json()["order"]["id"])
    with tenant_context(tenant_a.tenant):
        assert LoyaltyAccount.objects.count() == 0 and PointsEntry.objects.count() == 0


def test_adjustments_expiry_and_reminder(
    client, shop, tenant_a, make_plan, make_customer, django_capture_on_commit_callbacks
) -> None:
    staff = shop["staff"]
    on(client, staff, tenant_a, make_plan)
    customer(client, make_customer, tenant_a)
    with tenant_context(tenant_a.tenant):
        from apps.accounts.models import User

        cid = str(User.objects.get(email="buyer@example.com", principal_type="customer").pk)
    found = call(client, "get", "/loyalty/customer-search?q=buyer", staff).json()
    assert [row["customer_id"] for row in found] == [cid]

    bad = call(client, "post", f"/loyalty/customers/{cid}/adjust", staff, {"points": 10})
    assert bad.status_code == 400 and "note" in bad.json()["fields"]
    too_much = call(
        client, "post", f"/loyalty/customers/{cid}/adjust", staff, {"points": -1, "note": "x"}
    )
    assert too_much.status_code == 409
    for pts, note in ((40, "Old lot"), (100, "New lot")):
        r = call(
            client, "post", f"/loyalty/customers/{cid}/adjust", staff, {"points": pts, "note": note}
        )
        assert r.status_code == 200, r.json()
    acc = account(tenant_a)
    now = timezone.now()
    with tenant_context(tenant_a.tenant):
        old = PointsEntry.objects.get(account=acc, note="Old lot")
        new = PointsEntry.objects.get(account=acc, note="New lot")
        old.expires_at, new.expires_at = now + timedelta(days=5), now + timedelta(days=60)
        old.save()
        new.save()
    # Spending uses the lot that expires first.
    r = call(
        client, "post", f"/loyalty/customers/{cid}/adjust", staff, {"points": -30, "note": "Used"}
    )
    assert r.json()["summary"]["balance"] == 110
    assert r.json()["summary"]["next_expiry_points"] == 10
    with tenant_context(tenant_a.tenant):
        old.refresh_from_db()
        assert old.remaining == 10

    # Reminder email once, then expiry of the old lot only.
    from apps.loyalty.tasks import expire_loyalty_points

    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        expire_loyalty_points()
    assert len(mail.outbox) == 1 and "10 points expire soon" in mail.outbox[0].subject
    expire_loyalty_points()
    assert len(mail.outbox) == 1  # once per lot
    with tenant_context(tenant_a.tenant):
        old.expires_at = now - timedelta(minutes=1)
        old.save()
    assert expire_loyalty_points() == 10
    acc = account(tenant_a)
    assert acc.balance == 100
    detail = call(client, "get", f"/loyalty/customers/{cid}", staff).json()
    assert detail["entries"][0]["kind"] == "expire" and detail["entries"][0]["points"] == -10
    listing = call(client, "get", "/loyalty/accounts", staff).json()
    assert listing["total_balance"] == 100 and listing["results"][0]["email"] == "buyer@example.com"


def test_signup_bonus_after_email_verification(
    client, shop, tenant_a, make_plan, django_capture_on_commit_callbacks
) -> None:
    on(client, shop["staff"], tenant_a, make_plan, signup_bonus=25)
    with django_capture_on_commit_callbacks(execute=True):
        r = client.post(
            f"{S}/auth/register",
            {
                "email": "new@example.com",
                "password": PASSWORD,
                "first_name": "New",
                "token_transport": "body",
            },
            format="json",
            HTTP_HOST=host("alpha"),
        )
    assert r.status_code == 201, r.json()
    token = r.json()["access_token"]
    assert store(client, "get", "/loyalty", token).json()["account"]["balance"] == 0
    raw = re.search(r"token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)
    v = client.post(
        f"{S}/auth/verify-email", {"token": raw}, format="json", HTTP_HOST=host("alpha")
    )
    assert v.status_code == 204
    mine = client.get(f"{S}/loyalty", HTTP_HOST=host("alpha"), **bearer(token)).json()
    assert mine["account"]["balance"] == 25 and mine["entries"][0]["note"] == "Welcome bonus"


def test_isolation_between_stores(
    client, shop, tenant_a, tenant_b, make_plan, make_customer
) -> None:
    on(client, shop["staff"], tenant_a, make_plan)
    customer(client, make_customer, tenant_a)
    with tenant_context(tenant_a.tenant):
        from apps.accounts.models import User

        buyer = User.objects.get(email="buyer@example.com", principal_type="customer")
        services.adjust(staff_user(tenant_a), buyer, 70, "Welcome")
    enable(tenant_b, make_plan, modules=("loyalty",), name="loyalty-b")
    with tenant_context(tenant_b.tenant):
        assert LoyaltyAccount.objects.count() == 0 and PointsEntry.objects.count() == 0
    b_staff = login(
        client, prefix="/api/v1/admin", host_name=host("bravo"), email="owner@bravo.test"
    )
    r = client.get(
        f"/api/v1/admin/loyalty/customers/{buyer.pk}",
        HTTP_HOST=host("bravo"),
        **bearer(b_staff.json()["access_token"]),
    )
    assert r.status_code == 404


@pytest.mark.django_db(transaction=True)
def test_concurrent_spending_cannot_overdraw(tenant_a, make_customer, make_plan) -> None:
    from apps.accounts.models import User

    make_customer(tenant_a, "race@example.com")
    enable(tenant_a, make_plan, modules=("loyalty",), name="loyalty")
    with tenant_context(tenant_a.tenant):
        buyer = User.objects.get(email="race@example.com", principal_type="customer")
        owner = staff_user(tenant_a)
        services.adjust(owner, buyer, 100, "Start")
    results: list[str] = []
    barrier = threading.Barrier(4)

    def spend():
        try:
            with tenant_context(tenant_a.tenant):
                barrier.wait()
                services.adjust(owner, buyer, -40, "Race")
                results.append("ok")
        except services.LoyaltyError as exc:
            results.append(exc.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=spend) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["insufficient_points", "insufficient_points", "ok", "ok"]
    with tenant_context(tenant_a.tenant):
        acc = LoyaltyAccount.objects.get(customer=buyer)
        lots = PointsEntry.objects.filter(account=acc, status="posted", points__gt=0)
        assert acc.balance == 20 == sum(lot.remaining for lot in lots)
