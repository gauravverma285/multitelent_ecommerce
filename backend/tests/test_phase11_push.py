"""Phase 11: push notifications (FCM) for the customer and seller apps."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.marketplace.models import LedgerEntry
from apps.notifications import push
from apps.notifications.models import DeviceToken, PushLog
from core.tenant_context import tenant_context

from .test_phase5_catalog import call
from .test_phase8_orders import ADDRESS, add, checkout, customer, paid_online_order, shop, store  # noqa: F401
from .test_phase9_marketplace import market, onboard, seller_call, seller_product  # noqa: F401

pytestmark = pytest.mark.django_db
TOKEN = "fcm-token-" + "a" * 140


class FakeFcm:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str, dict]] = []
        self.invalid: set[str] = set()

    def send(self, token, title, body, data):
        if token in self.invalid:
            return push.SendResult(invalid_token=True)
        self.sent.append((token, title, body, data))
        return push.SendResult(ok=True)

    def bodies(self, token=TOKEN) -> list[str]:
        return [b for t, _, b, _ in self.sent if t == token]


@pytest.fixture
def fcm(monkeypatch) -> FakeFcm:
    fake = FakeFcm()
    monkeypatch.setattr(push, "get_client", lambda: fake)
    return fake


def register(client, token, device=TOKEN, platform="android", slug="alpha"):
    return store(
        client,
        "post",
        "/account/devices",
        token,
        {"token": device, "platform": platform},
        slug=slug,
    )


def test_device_registration_preferences_and_isolation(
    client, shop, tenant_a, tenant_b, make_customer
) -> None:
    asha = customer(client, make_customer, tenant_a)
    assert register(client, None).status_code == 401
    assert register(client, asha, device="has space").status_code == 400
    assert register(client, asha, platform="windows").status_code == 400
    assert register(client, asha).status_code == 204
    assert register(client, asha).status_code == 204  # refresh, no duplicate

    # Someone else signs in on the same phone: the token moves to them.
    ravi = customer(client, make_customer, tenant_a, email="ravi@example.com")
    assert register(client, ravi).status_code == 204
    with tenant_context(tenant_a.tenant):
        devices = list(DeviceToken.objects.select_related("user"))
        assert len(devices) == 1 and devices[0].user.email == "ravi@example.com"
        assert devices[0].app == "customer"

    # The same token in another store is a separate registration.
    other = customer(client, make_customer, tenant_b, slug="bravo")
    assert register(client, other, slug="bravo").status_code == 204
    with tenant_context(tenant_b.tenant):
        assert DeviceToken.objects.count() == 1

    prefs = store(client, "get", "/account/notifications", ravi).json()
    assert prefs == {"order_updates": True, "delivery": True, "returns": True}
    r = store(client, "patch", "/account/notifications", ravi, {"delivery": False})
    assert r.status_code == 200 and r.json()["delivery"] is False
    assert store(client, "get", "/account/notifications", asha).json()["delivery"] is True
    bad = store(client, "patch", "/account/notifications", ravi, {"payouts": False})
    assert bad.status_code == 200 and "payouts" not in bad.json()  # seller setting: ignored

    r = store(client, "post", "/account/devices/unregister", ravi, {"token": TOKEN})
    assert r.status_code == 204
    with tenant_context(tenant_a.tenant):
        assert DeviceToken.objects.count() == 0


def test_order_lifecycle_pushes_once_and_respects_preferences(
    client, shop, tenant_a, make_customer, fcm, django_capture_on_commit_callbacks
) -> None:
    token = customer(client, make_customer, tenant_a)
    register(client, token)
    staff = shop["staff"]
    add(client, token, shop["variant"], 3)
    with django_capture_on_commit_callbacks(execute=True):
        order = checkout(client, token).json()["order"]
    oid, number, line = order["id"], order["number"], order["lines"][0]["id"]
    assert fcm.bodies() == [f"Order {number} is confirmed."]
    title, data = fcm.sent[0][1], fcm.sent[0][3]
    assert title == tenant_a.tenant.name and data == {"type": "order", "number": number}

    with django_capture_on_commit_callbacks(execute=True):
        call(client, "post", f"/orders/{oid}/status", staff, {"status": "packed"})  # no push
        call(
            client, "post", f"/orders/{oid}/notes", staff, {"message": "Fragile", "internal": True}
        )
        call(client, "post", f"/orders/{oid}/shipments", staff, {"lines": {line: 2}})
    assert fcm.bodies()[1:] == [f"Part of order {number} has shipped."]

    store(client, "patch", "/account/notifications", token, {"delivery": False})
    with django_capture_on_commit_callbacks(execute=True):
        call(client, "post", f"/orders/{oid}/shipments", staff, {})
    assert len(fcm.sent) == 2  # delivery updates switched off

    store(client, "patch", "/account/notifications", token, {"delivery": True})
    with django_capture_on_commit_callbacks(execute=True):
        call(client, "post", f"/orders/{oid}/status", staff, {"status": "delivered"})
    assert fcm.bodies()[-1] == f"Order {number} was delivered."

    # The same event never goes out twice (task retry, duplicate trigger).
    from apps.notifications.tasks import send_push

    with tenant_context(tenant_a.tenant):
        log = PushLog.objects.get(key__endswith=":delivered")
        again = send_push.delay(
            tenant_id=str(tenant_a.tenant.pk),
            user_id=str(log.user_id_ref),
            app="customer",
            category="delivery",
            key=log.key,
            title="x",
            body="x",
            data={},
        ).get()
    assert again == 0 and len(fcm.bodies()) == 3


def test_return_decision_and_refund_are_pushed(
    client, shop, tenant_a, make_customer, fcm, django_capture_on_commit_callbacks
) -> None:
    token = customer(client, make_customer, tenant_a)
    register(client, token)
    order = paid_online_order(client, token, shop, 1)
    oid, number, line = order["id"], order["number"], order["lines"][0]["id"]
    staff = shop["staff"]
    call(client, "post", f"/orders/{oid}/shipments", staff, {})
    call(client, "post", f"/orders/{oid}/status", staff, {"status": "delivered"})
    r = store(
        client,
        "post",
        f"/account/orders/{number}/returns",
        token,
        {"reason": "damaged", "lines": {line: 1}},
    )
    rid = r.json()["returns"][0]["id"]
    with django_capture_on_commit_callbacks(execute=True):
        call(client, "post", f"/returns/{rid}/approve", staff, {"note": "Sorry!"})
        call(client, "post", f"/returns/{rid}/receive", staff, {"restock": True})
        call(client, "post", f"/returns/{rid}/refund", staff)
    bodies = fcm.bodies()
    assert any(b.startswith("Return ") and "approved. Sorry!" in b for b in bodies)
    assert any(b.startswith("Refund of INR 250.00") for b in bodies)
    assert not any("received" in b for b in bodies)


def test_invalid_tokens_are_removed_and_no_credentials_sends_nothing(
    client, shop, tenant_a, make_customer, fcm, monkeypatch, django_capture_on_commit_callbacks
) -> None:
    token = customer(client, make_customer, tenant_a)
    register(client, token)
    register(client, token, device="second-device-token", platform="ios")
    fcm.invalid.add(TOKEN)
    add(client, token, shop["variant"], 1)
    with django_capture_on_commit_callbacks(execute=True):
        checkout(client, token)
    assert fcm.bodies("second-device-token") and not fcm.bodies()
    with tenant_context(tenant_a.tenant):
        assert list(DeviceToken.objects.values_list("token", flat=True)) == ["second-device-token"]

    monkeypatch.setattr(push, "get_client", lambda: None)
    add(client, token, shop["variant"], 1)
    with django_capture_on_commit_callbacks(execute=True):
        r = checkout(client, token)
    assert r.status_code == 201 and len(fcm.sent) == 1


def test_seller_gets_new_order_and_payout_pushes(
    client, market, tenant_a, make_customer, fcm, django_capture_on_commit_callbacks
) -> None:
    staff = market["staff"]
    seller = onboard(client, staff, tenant_a)
    r = seller_call(
        client,
        "post",
        "/devices",
        seller["token"],
        {"token": "seller-phone", "platform": "android"},
    )
    assert r.status_code == 204
    # Seller tokens are not accepted by the customer endpoints, and the reverse.
    assert store(
        client, "post", "/account/devices", seller["token"], {"token": "x", "platform": "android"}
    ).status_code in (401, 403)
    prefs = seller_call(client, "get", "/notifications", seller["token"]).json()
    assert prefs["seller_orders"] is True and prefs["payouts"] is True

    product = seller_product(client, seller["token"])
    call(client, "post", f"/marketplace/product-approvals/{product['id']}/approve", staff)
    buyer = customer(client, make_customer, tenant_a)
    add(client, buyer, product["variants"][0]["id"], 1)
    with django_capture_on_commit_callbacks(execute=True):
        number = checkout(client, buyer).json()["order"]["number"]
    assert fcm.bodies("seller-phone") == [f"New order {number}-V1 to accept."]
    assert fcm.sent[0][3]["type"] == "seller_order"

    so = seller_call(client, "get", "/orders", seller["token"]).json()["results"][0]
    for step in ("accept", "pack"):
        seller_call(client, "post", f"/orders/{so['id']}/{step}", seller["token"])
    seller_call(
        client, "post", f"/orders/{so['id']}/dispatch", seller["token"], {"carrier": "DTDC"}
    )
    oid = call(client, "get", "/orders", staff).json()["results"][0]["id"]
    r = call(client, "post", f"/orders/{oid}/status", staff, {"status": "delivered"})
    assert r.status_code == 200, r.json()

    with tenant_context(tenant_a.tenant):
        LedgerEntry.objects.filter(kind="earning").update(
            available_at=timezone.now() - timedelta(minutes=1)
        )
    with django_capture_on_commit_callbacks(execute=True):
        r = call(
            client,
            "post",
            "/marketplace/payouts",
            staff,
            {"seller": seller["id"], "amount": "100", "reference": "UTR9"},
        )
    assert r.status_code == 201, r.json()
    assert fcm.bodies("seller-phone")[-1] == "Payout of 100.00 recorded (reference UTR9)."


def test_fcm_client_classifies_responses(monkeypatch) -> None:
    import io
    import json
    import urllib.error

    client = push.FcmClient(
        {"project_id": "p", "client_email": "svc@p.iam", "private_key": "unused"}
    )
    monkeypatch.setattr(client, "_access_token", lambda: "tok")

    def failing(code, status):
        def urlopen(req, timeout):
            body = io.BytesIO(json.dumps({"error": {"status": status}}).encode())
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, body)

        return urlopen

    monkeypatch.setattr("urllib.request.urlopen", failing(404, "NOT_FOUND"))
    assert client.send("t", "a", "b", {}).invalid_token
    monkeypatch.setattr("urllib.request.urlopen", failing(400, "INVALID_ARGUMENT"))
    assert client.send("t", "a", "b", {}).invalid_token
    monkeypatch.setattr("urllib.request.urlopen", failing(503, "UNAVAILABLE"))
    assert client.send("t", "a", "b", {}).retry
    monkeypatch.setattr("urllib.request.urlopen", failing(403, "PERMISSION_DENIED"))
    r = client.send("t", "a", "b", {})
    assert not (r.ok or r.retry or r.invalid_token)
