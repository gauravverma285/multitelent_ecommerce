"""Phase 13 step 8: WhatsApp Cloud API order updates.

Meta is never called: ``http.send`` is replaced by a router that answers with responses shaped
like Meta's documented examples (tests/fixtures/whatsapp).
"""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import hashlib
import hmac
import json
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.integrations import http
from apps.whatsapp import driver
from apps.whatsapp.models import WhatsAppConsent, WhatsAppMessage
from apps.whatsapp.services import normalize_phone
from core.tenant_context import tenant_context

from .conftest import host
from .test_phase5_catalog import call
from .test_phase8_orders import ADDRESS, add, checkout, customer, shop, store  # noqa: F401
from .test_phase13_couriers import enable

pytestmark = pytest.mark.django_db
FIX = Path(__file__).parent / "fixtures" / "whatsapp"
PHONE_ID = "106540352242922"
WABA = "102290129340398"
APP_SECRET = "app-secret-for-tests-7731"
TOKEN = "EAAG-test-token-not-real"
WAMID = "wamid.HBgLMTY1MDM4Nzk0MzkVAgARGBI3MTE5MjVBOTE3MDk5QUVFM0YA"
FAILED_WAMID = "wamid.HBgLMTY1MDM4Nzk0MzkVAgARGBI0QUQ2MjA4NEYyRkExNjMyREUA"


def doc(name: str) -> bytes:
    return (FIX / f"{name}.json").read_bytes()


@pytest.fixture
def meta(monkeypatch):
    """Answers like the Graph API. ``replies`` queues (status, body) answers per path; every
    request is recorded in ``sent``; ``ids`` gives the message ids of successive sends."""
    sent: list[dict] = []
    replies: dict[str, list[tuple[int, bytes]]] = {}
    ids: list[str] = []

    def fake_send(method, url, *, headers, body, timeout):
        parts = urllib.parse.urlsplit(url)
        assert url.startswith(f"{driver.GRAPH}/{driver.VERSION}/"), url
        path = parts.path.removeprefix(f"/{driver.VERSION}/")
        sent.append(
            {
                "method": method,
                "path": path,
                "query": dict(urllib.parse.parse_qsl(parts.query)),
                "headers": headers,
                "json": json.loads(body) if body else None,
            }
        )
        if replies.get(path):
            status, payload = replies[path].pop(0)
            return http.HttpResponse(status, payload)
        if path == PHONE_ID and method == "GET":
            return http.HttpResponse(200, doc("phone_number"))
        if path == f"{WABA}/message_templates":
            return http.HttpResponse(200, doc("templates"))
        if path == f"{PHONE_ID}/messages":
            data = json.loads(doc("send"))
            if ids:
                data["messages"][0]["id"] = ids.pop(0)
            return http.HttpResponse(200, json.dumps(data).encode())
        raise AssertionError(f"unexpected call {method} {path}")

    monkeypatch.setattr(http, "send", fake_send)
    return SimpleNamespace(sent=sent, replies=replies, ids=ids)


def account_body(**over):
    return {
        "provider": "whatsapp_cloud",
        "label": "WhatsApp",
        "credentials": {
            "phone_number_id": PHONE_ID,
            "waba_id": WABA,
            "access_token": TOKEN,
            "app_secret": APP_SECRET,
        },
        **over,
    }


EVENTS = {
    "order_confirmed": {
        "enabled": True,
        "template": "order_confirmation",
        "language": "en_US",
        "params": ["customer_name", "order_number", "amount"],
    },
    "shipped": {
        "enabled": True,
        "template": "order_shipped",
        "language": "en",
        "params": ["order_number", "courier", "awb", "tracking_link"],
    },
    "refund_issued": {
        "enabled": True,
        "template": "refund_done",
        "language": "en",
        "params": ["order_number", "amount", "store_name"],
    },
}


def setup_whatsapp(client, staff, tenant, make_plan, events=EVENTS):
    """Module on, account connected, tested and enabled, events mapped."""
    enable(tenant, make_plan, modules=("whatsapp",), name="whatsapp")
    r = call(client, "post", "/integrations/accounts", staff, account_body())
    assert r.status_code == 201, r.json()
    aid = r.json()["id"]
    tested = call(client, "post", f"/integrations/accounts/{aid}/test", staff).json()
    assert tested["last_check_ok"] is True, tested
    assert tested["last_check_message"] == (
        "Connected to +91 80 4718 2299 (Alpha Store), quality GREEN."
    )
    acc = call(client, "patch", f"/integrations/accounts/{aid}", staff, {"enabled": True}).json()
    s = call(client, "patch", "/integrations/whatsapp", staff, {"account": aid, "events": events})
    assert s.status_code == 200, s.json()
    return acc


def sign(body: bytes, secret: str = APP_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def hook(client, body: bytes, signature: str | None = None, slug: str = "alpha"):
    return client.generic(
        "POST",
        "/api/v1/store/whatsapp-webhook",
        body,
        content_type="application/json",
        HTTP_HOST=host(slug),
        HTTP_X_HUB_SIGNATURE_256=sign(body) if signature is None else signature,
    )


def messages(tenant):
    with tenant_context(tenant.tenant):
        return list(WhatsAppMessage.objects.order_by("created_at"))


# ---------------------------------------------------------------------------
def test_phone_numbers_are_normalised_to_whatsapp_ids():
    assert normalize_phone("98765 43210") == "919876543210"
    assert normalize_phone("09876543210") == "919876543210"
    assert normalize_phone("+91 98765-43210") == "919876543210"
    assert normalize_phone("919876543210") == "919876543210"
    assert normalize_phone("+44 7700 900123") == "447700900123"
    assert normalize_phone("0044 7700 900123") == "447700900123"
    assert normalize_phone("5551234") is None
    assert normalize_phone("12345 67890") is None  # not an Indian mobile
    assert normalize_phone("+91 12345 67890") is None
    assert normalize_phone("") is None


def test_offered_with_the_module_checks_keys_and_validates_settings(
    client, shop, tenant_a, make_plan, meta
):
    staff = shop["staff"]
    codes = {p["code"] for p in call(client, "get", "/integrations/providers", staff).json()}
    assert "whatsapp_cloud" not in codes
    assert store(client, "get", "/checkout/options").json()["whatsapp_updates"] is False

    acc = setup_whatsapp(client, staff, tenant_a, make_plan)
    check = meta.sent[0]
    assert check["path"] == PHONE_ID
    assert check["query"] == {"fields": "display_phone_number,verified_name,quality_rating"}
    assert check["headers"]["Authorization"] == f"Bearer {TOKEN}"
    listed = call(client, "get", f"/integrations/accounts/{acc['id']}", staff).json()
    assert TOKEN not in json.dumps(listed) and APP_SECRET not in json.dumps(listed)

    s = call(client, "get", "/integrations/whatsapp", staff).json()
    assert s["account_ready"] is True and s["offer_at_checkout"] is True
    assert s["verify_token"] == acc["callback_token"]
    assert s["callback_url_path"] == "/api/v1/store/whatsapp-webhook"
    assert s["events"]["delivered"] == {
        "enabled": False,
        "template": "",
        "language": "en",
        "params": [],
    }
    assert [c["code"] for c in s["event_choices"]][:2] == ["order_confirmed", "shipped"]

    bad = call(
        client,
        "patch",
        "/integrations/whatsapp",
        staff,
        {
            "events": {
                "delivered": {"enabled": True},
                "shipped": {"language": "English"},
                "order_confirmed": {"params": ["customer_name", "password"]},
            }
        },
    )
    assert bad.status_code == 400
    assert set(bad.json()["fields"]) == {
        "events.delivered.template",
        "events.shipped.language",
        "events.order_confirmed.params",
    }
    other = call(
        client,
        "patch",
        "/integrations/whatsapp",
        staff,
        # Another id: change the last character (never to itself).
        {"account": acc["id"][:-1] + ("1" if acc["id"].endswith("0") else "0")},
    )
    assert other.status_code == 400 and "account" in other.json()["fields"]

    # Approved templates only, with how many values each body needs.
    templates = call(client, "get", "/integrations/whatsapp/templates", staff).json()
    assert [(t["name"], t["language"], t["params"]) for t in templates] == [
        ("order_confirmation", "en_US", 3),
        ("order_shipped", "en", 4),
    ]
    assert meta.sent[-1]["query"]["fields"] == "name,language,status,category,components"

    assert store(client, "get", "/checkout/options").json()["whatsapp_updates"] is True


def test_only_customers_who_opt_in_get_messages(
    client,
    shop,
    tenant_a,
    make_customer,
    make_plan,
    meta,
    django_capture_on_commit_callbacks,
):
    staff = shop["staff"]
    setup_whatsapp(client, staff, tenant_a, make_plan)
    meta.sent.clear()

    # No tick: nothing recorded, nothing sent.
    token = customer(client, make_customer, tenant_a, "quiet@example.com")
    add(client, token, shop["variant"], 1)
    with django_capture_on_commit_callbacks(execute=True):
        assert checkout(client, token).status_code == 201
    assert messages(tenant_a) == [] and meta.sent == []

    # Ticked at checkout: the confirmation goes out with the mapped values.
    token = customer(client, make_customer, tenant_a, "asha@example.com")
    add(client, token, shop["variant"], 2)
    with django_capture_on_commit_callbacks(execute=True):
        r = checkout(client, token, whatsapp_opt_in=True)
    assert r.status_code == 201, r.json()
    order = r.json()["order"]
    sent = meta.sent[-1]
    assert sent["path"] == f"{PHONE_ID}/messages" and sent["method"] == "POST"
    assert sent["json"] == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": "+919876543210",
        "type": "template",
        "template": {
            "name": "order_confirmation",
            "language": {"code": "en_US"},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": "Asha Rao"},
                        {"type": "text", "text": order["number"]},
                        {"type": "text", "text": "₹550.00"},
                    ],
                }
            ],
        },
    }
    [msg] = messages(tenant_a)
    assert (msg.status, msg.provider_message_id, msg.event) == (
        "accepted",
        WAMID,
        "order_confirmed",
    )
    with tenant_context(tenant_a.tenant):
        consent = WhatsAppConsent.objects.get(phone="919876543210")
    assert (consent.opted_in, consent.source) == (True, "checkout")

    # The admin message log, also per order.
    log = call(client, "get", f"/integrations/whatsapp/messages?order={order['id']}", staff).json()
    assert [(m["event_label"], m["status"]) for m in log] == [("Order confirmed", "accepted")]

    # Shipped by hand: courier, AWB and the customer's order page link.
    with django_capture_on_commit_callbacks(execute=True):
        r = call(
            client,
            "post",
            f"/orders/{order['id']}/shipments",
            staff,
            {"carrier": "Delhivery", "tracking_number": "DL123"},
        )
    assert r.status_code in (200, 201), r.json()
    params = [p["text"] for p in meta.sent[-1]["json"]["template"]["components"][0]["parameters"]]
    assert params == [
        order["number"],
        "Delhivery",
        "DL123",
        f"http://alpha.localhost/account/orders/{order['number']}",
    ]
    # An event switched off (out for delivery is not mapped) sends nothing.
    before = len(meta.sent)
    with django_capture_on_commit_callbacks(execute=True):
        sid = r.json()["shipments"][0]["id"]
        call(
            client,
            "patch",
            f"/orders/{order['id']}/shipments/{sid}",
            staff,
            {"status": "out_for_delivery"},
        )
    assert len(meta.sent) == before


def test_webhook_verification_receipts_and_stop(
    client,
    shop,
    tenant_a,
    make_customer,
    make_plan,
    meta,
    django_capture_on_commit_callbacks,
):
    staff = shop["staff"]
    acc = setup_whatsapp(client, staff, tenant_a, make_plan)

    # Meta's handshake: the challenge comes back only with our verify token.
    url = "/api/v1/store/whatsapp-webhook"
    q = {"hub.mode": "subscribe", "hub.challenge": "1158201444"}
    ok = client.get(url, {**q, "hub.verify_token": acc["callback_token"]}, HTTP_HOST=host("alpha"))
    assert ok.status_code == 200 and ok.content == b"1158201444"
    bad = client.get(url, {**q, "hub.verify_token": "guess"}, HTTP_HOST=host("alpha"))
    assert bad.status_code == 403

    token = customer(client, make_customer, tenant_a, "asha@example.com")
    add(client, token, shop["variant"], 1)
    meta.ids.extend([WAMID])
    with django_capture_on_commit_callbacks(execute=True):
        order = checkout(client, token, whatsapp_opt_in=True).json()["order"]

    # Receipts: signed with the app secret, or refused.
    body = doc("status_delivered")
    assert hook(client, body, signature="sha256=" + "0" * 64).status_code == 401
    assert hook(client, body, signature="").status_code == 401
    r = hook(client, body)
    assert r.status_code == 200 and r.json() == {"statuses": 1, "opt_outs": 0, "ignored": 0}
    [msg] = messages(tenant_a)
    assert msg.status == "delivered" and msg.delivered_at is not None
    read = json.loads(body)
    read["entry"][0]["changes"][0]["value"]["statuses"][0]["status"] = "read"
    raw = json.dumps(read).encode()
    hook(client, raw)
    assert messages(tenant_a)[0].status == "read"
    hook(client, body)  # a late "delivered" does not go back
    assert messages(tenant_a)[0].status == "read"

    # A number this store does not have: acknowledged, nothing changes.
    other = json.loads(body)
    other["entry"][0]["changes"][0]["value"]["metadata"]["phone_number_id"] = "999999999"
    raw = json.dumps(other).encode()
    assert hook(client, raw, signature="sha256=x").json() == {
        "statuses": 0,
        "opt_outs": 0,
        "ignored": 1,
    }

    # STOP from the customer: no more messages.
    r = hook(client, doc("inbound_text"))
    assert r.json()["opt_outs"] == 1
    with tenant_context(tenant_a.tenant):
        consent = WhatsAppConsent.objects.get(phone="919876543210")
    assert (consent.opted_in, consent.source) == (False, "reply")
    before = len(meta.sent)
    with django_capture_on_commit_callbacks(execute=True):
        call(
            client,
            "post",
            f"/orders/{order['id']}/shipments",
            staff,
            {"carrier": "Delhivery", "tracking_number": "DL9"},
        )
    assert len(meta.sent) == before and len(messages(tenant_a)) == 1

    # The incoming calls are in the account's log.
    calls = call(client, "get", f"/integrations/accounts/{acc['id']}/calls", staff).json()
    incoming = [c for c in calls if c["direction"] == "in"]
    assert incoming and incoming[0]["path"] == "/api/v1/store/whatsapp-webhook"
    assert any(c["status_code"] == 401 for c in incoming)


def test_failed_status_rate_limits_and_a_rejected_token(
    client,
    shop,
    tenant_a,
    make_customer,
    make_plan,
    meta,
    monkeypatch,
    django_capture_on_commit_callbacks,
):
    from apps.whatsapp import services, tasks

    staff = shop["staff"]
    acc = setup_whatsapp(client, staff, tenant_a, make_plan)
    queued: list[str] = []
    monkeypatch.setattr(tasks.send_whatsapp, "delay", lambda **kw: queued.append(kw["message_id"]))

    # Throughput limit: kept queued and retried (Celery retries RetryLater), then accepted.
    path = f"{PHONE_ID}/messages"
    meta.replies[path] = [(400, doc("error_rate_limit")), (429, doc("error_rate_limit"))]
    meta.ids.extend([FAILED_WAMID])
    token = customer(client, make_customer, tenant_a, "asha@example.com")
    add(client, token, shop["variant"], 1)
    with django_capture_on_commit_callbacks(execute=True):
        order = checkout(client, token, whatsapp_opt_in=True).json()["order"]
    [mid] = queued
    with tenant_context(tenant_a.tenant):
        for _ in range(2):
            with pytest.raises(services.RetryLater):
                services.send(mid, final=False)
        assert WhatsAppMessage.objects.get(pk=mid).status == "queued"
        assert services.send(mid, final=False) == "accepted"
        assert services.send(mid, final=False) == "accepted"  # sent once only
    [msg] = messages(tenant_a)
    assert (msg.attempts, msg.provider_message_id, msg.error) == (3, FAILED_WAMID, "")
    assert len([s for s in meta.sent if s["path"] == path]) == 3

    # Meta reports it undelivered.
    hook(client, doc("status_failed"))
    msg = messages(tenant_a)[0]
    assert msg.status == "failed"
    assert msg.error.startswith("This message was not delivered") and "131049" in msg.error

    # Still limited on the last attempt: failed, with the reason.
    with django_capture_on_commit_callbacks(execute=True):
        r = call(
            client,
            "post",
            f"/orders/{order['id']}/shipments",
            staff,
            {"carrier": "Delhivery", "tracking_number": "DL6", "lines": {}},
        )
    assert r.status_code in (200, 201), r.json()
    meta.replies[path] = [(429, doc("error_rate_limit"))]
    with tenant_context(tenant_a.tenant):
        assert services.send(queued[-1], final=True) == "failed"
    assert "limiting" in messages(tenant_a)[-1].error

    # The token stops working: the account needs attention, the message fails, no retries.
    with tenant_context(tenant_a.tenant):
        from apps.orders.models import Order

        o = Order.objects.get(pk=order["id"])
        with django_capture_on_commit_callbacks(execute=True):
            services.on_refund(o, SimpleNamespace(pk="r9", amount="10"))
        meta.replies[path] = [(401, doc("error_token"))]
        assert services.send(queued[-1], final=False) == "failed"
    refund = messages(tenant_a)[-1]
    assert (refund.event, refund.status, refund.attempts) == ("refund_issued", "failed", 1)
    assert "access token" in refund.error
    account = call(client, "get", f"/integrations/accounts/{acc['id']}", staff).json()
    assert account["status"] == "error"
    assert call(client, "get", "/integrations/whatsapp", staff).json()["account_ready"] is False


def test_the_task_retries_until_its_last_attempt(monkeypatch):
    from apps.whatsapp import services, tasks

    calls: list[bool] = []

    def fake_send(message_id, *, final):
        calls.append(final)
        if not final:
            raise services.RetryLater("limited")
        return "failed"

    monkeypatch.setattr(services, "send", fake_send)
    task = tasks.send_whatsapp
    assert task.max_retries == 4
    retried = []
    monkeypatch.setattr(
        task, "retry", lambda **kw: retried.append(kw["countdown"]) or RuntimeError("retry")
    )
    for n in range(5):
        task.push_request(retries=n)
        try:
            if n < 4:
                with pytest.raises(RuntimeError):
                    task.run(tenant_id="t", message_id="m")
            else:
                assert task.run(tenant_id="t", message_id="m") == "failed"
        finally:
            task.pop_request()
    assert calls == [False, False, False, False, True]
    assert retried == [60, 120, 240, 480]


def test_refunds_and_failed_deliveries_and_missing_values(
    client,
    shop,
    tenant_a,
    make_customer,
    make_plan,
    meta,
    django_capture_on_commit_callbacks,
):
    staff = shop["staff"]
    events = {
        **EVENTS,
        "delivery_failed": {
            "enabled": True,
            "template": "delivery_missed",
            "language": "en",
            "params": ["order_number", "courier"],
        },
    }
    setup_whatsapp(client, staff, tenant_a, make_plan, events=events)
    token = customer(client, make_customer, tenant_a, "asha@example.com")
    add(client, token, shop["variant"], 1)
    with django_capture_on_commit_callbacks(execute=True):
        order = checkout(client, token, whatsapp_opt_in=True).json()["order"]

    # A failed delivery attempt before any courier is known: logged as failed, with the reason.
    from apps.orders.models import Order
    from apps.whatsapp.services import on_delivery_failed, on_refund

    with tenant_context(tenant_a.tenant):
        o = Order.objects.get(pk=order["id"])
        fake_shipment = SimpleNamespace(pk="s1", order=o, carrier="", tracking_number="")
        with django_capture_on_commit_callbacks(execute=True):
            on_delivery_failed(fake_shipment)
            on_refund(o, SimpleNamespace(pk="r1", amount="120.50"))
            on_refund(o, SimpleNamespace(pk="r1", amount="120.50"))  # once per refund
    failed, refund = messages(tenant_a)[1:]
    assert (failed.event, failed.status) == ("delivery_failed", "failed")
    assert failed.error == "Nothing to send for courier."
    assert refund.event == "refund_issued" and refund.status == "accepted"
    assert refund.params == [order["number"], "₹120.50", "Alpha"]


def test_customer_account_choice(client, shop, tenant_a, make_customer, make_plan, meta):
    token = customer(client, make_customer, tenant_a, "asha@example.com")
    path = "/account/whatsapp"
    assert store(client, "get", path, token).json() == {
        "offered": False,
        "opted_in": False,
        "phone": "",
    }
    assert store(client, "patch", path, token, {"opted_in": True}).status_code == 409

    setup_whatsapp(client, shop["staff"], tenant_a, make_plan)
    bad = store(client, "patch", path, token, {"opted_in": True, "phone": "12345"})
    assert bad.status_code == 400 and "phone" in bad.json()["fields"]
    on = store(client, "patch", path, token, {"opted_in": True, "phone": "98765 43210"}).json()
    assert on == {"offered": True, "opted_in": True, "phone": "+919876543210"}
    # A new number: the old one is switched off.
    moved = store(client, "patch", path, token, {"opted_in": True, "phone": "+91 91234 56789"})
    assert moved.json()["phone"] == "+919123456789"
    with tenant_context(tenant_a.tenant):
        assert not WhatsAppConsent.objects.get(phone="919876543210").opted_in
    off = store(client, "patch", path, token, {"opted_in": False}).json()
    assert off == {"offered": True, "opted_in": False, "phone": "+919123456789"}
    assert store(client, "get", path).status_code == 401


def test_another_store_cannot_use_this_stores_webhook(
    client,
    shop,
    tenant_a,
    tenant_b,
    make_customer,
    make_plan,
    meta,
    django_capture_on_commit_callbacks,
):
    acc = setup_whatsapp(client, shop["staff"], tenant_a, make_plan)
    token = customer(client, make_customer, tenant_a, "asha@example.com")
    add(client, token, shop["variant"], 1)
    with django_capture_on_commit_callbacks(execute=True):
        checkout(client, token, whatsapp_opt_in=True)

    # Store B has no WhatsApp account: A's receipts and A's verify token mean nothing there.
    r = hook(client, doc("status_delivered"), slug="bravo")
    assert r.json() == {"statuses": 0, "opt_outs": 0, "ignored": 1}
    q = {"hub.mode": "subscribe", "hub.challenge": "1", "hub.verify_token": acc["callback_token"]}
    assert (
        client.get("/api/v1/store/whatsapp-webhook", q, HTTP_HOST=host("bravo")).status_code == 403
    )
    assert messages(tenant_a)[0].status == "accepted"
    with tenant_context(tenant_b.tenant):
        assert WhatsAppMessage.objects.count() == 0
        assert WhatsAppConsent.objects.count() == 0
