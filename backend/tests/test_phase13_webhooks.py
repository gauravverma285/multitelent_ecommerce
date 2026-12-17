"""Phase 13 step 2: outgoing webhooks (signed, retried, logged; module ``webhooks``)."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import hashlib
import hmac
import json
import socket
from datetime import timedelta

import pytest
from django.core import mail
from django.db import transaction
from django.utils import timezone

from apps.webhooks import events, sender, services
from apps.webhooks.models import WebhookDelivery, WebhookEndpoint, WebhookEvent
from apps.webhooks.tasks import prune_webhook_events
from core.tenant_context import tenant_context

from .test_phase5_catalog import call, make_product
from .test_phase8_orders import add, checkout, customer, shop  # noqa: F401

pytestmark = pytest.mark.django_db

URL = "https://hooks.example.com/commerce"
ALL = list(events.EVENTS)


def enable(tenant, make_plan, slug="alpha"):
    from apps.modules.services import set_module_enabled
    from apps.subscriptions.services import assign_plan

    assign_plan(tenant.tenant, make_plan(f"hooks-{slug}", modules=("webhooks",)))
    with tenant_context(tenant.tenant):
        set_module_enabled("webhooks", True)


@pytest.fixture
def receiver(monkeypatch):
    """Stands in for the store's server: records each POST and answers from a script."""
    got: list[dict] = []
    answers: list[object] = []

    def post(url, body, headers):
        got.append({"url": url, "body": json.loads(body), "raw": body, "headers": headers})
        answer = answers.pop(0) if answers else 200
        if isinstance(answer, Exception):
            raise answer
        return sender.Result(answer, "ok" if answer == 200 else "nope", 12)

    monkeypatch.setattr(sender, "post", post)
    return {"got": got, "answers": answers}


def flush(tenant) -> None:
    """What the worker does after commit (tests never commit) and what beat does for retries."""
    with tenant_context(tenant.tenant):
        services.send_due()


def make_endpoint(client, staff, events_=None, url=URL):
    r = call(client, "post", "/webhooks/endpoints", staff, {"url": url, "events": events_ or ALL})
    assert r.status_code == 201, r.json()
    return r.json()


def verify(delivery: dict, secret: str) -> bool:
    t, v1 = (p.split("=", 1)[1] for p in delivery["headers"]["X-Commerce-Signature"].split(","))
    mac = hmac.new(secret.encode(), f"{t}.".encode() + delivery["raw"], hashlib.sha256)
    return hmac.compare_digest(mac.hexdigest(), v1)


def test_module_gate_and_endpoint_rules(client, shop, tenant_a, make_plan, receiver) -> None:
    staff = shop["staff"]
    assert call(client, "get", "/webhooks/endpoints", staff).status_code == 404  # module off
    enable(tenant_a, make_plan)

    types = call(client, "get", "/webhooks/events", staff).json()
    assert [t["type"] for t in types] == ALL

    for url, why in [
        ("http://hooks.example.com/x", "https"),
        ("https://10.0.0.7/x", "private"),
        ("https://localhost/x", "private"),
        ("https://user:pw@hooks.example.com/x", "user name"),
    ]:
        bad = call(client, "post", "/webhooks/endpoints", staff, {"url": url, "events": ALL})
        assert bad.status_code == 400 and why in bad.json()["fields"]["url"][0], (url, bad.json())
    bad = call(
        client, "post", "/webhooks/endpoints", staff, {"url": URL, "events": ["order.eaten"]}
    )
    assert bad.status_code == 400 and "events" in bad.json()["fields"]
    bad = call(client, "post", "/webhooks/endpoints", staff, {"url": URL, "events": []})
    assert bad.status_code == 400

    ep = make_endpoint(client, staff, ["order.created", "order.paid"])
    assert ep["secret"].startswith("whsec_") and ep["events"] == ["order.created", "order.paid"]
    listed = call(client, "get", "/webhooks/endpoints", staff).json()
    assert "secret" not in listed[0]
    with tenant_context(tenant_a.tenant):
        assert ep["secret"] not in WebhookEndpoint.objects.get(pk=ep["id"]).secret_enc

    rotated = call(client, "post", f"/webhooks/endpoints/{ep['id']}/rotate-secret", staff).json()
    assert rotated["secret"].startswith("whsec_") and rotated["secret"] != ep["secret"]

    # A test event goes out at once, signed with the current secret.
    t = call(client, "post", f"/webhooks/endpoints/{ep['id']}/test", staff)
    assert t.status_code == 200 and t.json()["status"] == "succeeded", t.json()
    assert t.json()["event_type"] == "ping" and t.json()["payload"]["type"] == "ping"
    assert verify(receiver["got"][-1], rotated["secret"])
    assert not verify(receiver["got"][-1], ep["secret"])


def test_order_lifecycle_events_are_signed_and_sent_once(
    client, shop, tenant_a, make_plan, make_customer, receiver
) -> None:
    enable(tenant_a, make_plan)
    staff = shop["staff"]
    ep = make_endpoint(client, staff)
    buyer = customer(client, make_customer, tenant_a)
    add(client, buyer, shop["variant"], 2)
    order = checkout(client, buyer).json()["order"]
    oid = order["id"]
    call(client, "post", f"/orders/{oid}/shipments", staff, {"carrier": "Delhivery"})
    shipped = call(client, "get", f"/orders/{oid}", staff).json()
    sid = shipped["shipments"][0]["id"]
    r = call(client, "patch", f"/orders/{oid}/shipments/{sid}", staff, {"status": "delivered"})
    assert r.json()["payment_status"] == "paid"  # cash collected on delivery
    call(client, "post", f"/orders/{oid}/notes", staff, {"message": "Thanks!", "internal": True})
    flush(tenant_a)

    got = receiver["got"]
    types = [g["body"]["type"] for g in got]
    assert sorted(types) == sorted(
        ["order.created", "order.shipped", "order.paid", "order.delivered"]
    ), types
    for g in got:
        assert g["url"] == URL and verify(g, ep["secret"])
        assert g["headers"]["X-Commerce-Event"] == g["body"]["type"]
        assert g["headers"]["X-Commerce-Event-Id"] == g["body"]["id"]
        assert g["body"]["store"] == "alpha"
    created = next(g["body"]["data"] for g in got if g["body"]["type"] == "order.created")
    assert created["number"] == order["number"] and created["payment_method"] == "cod"
    assert [(ln["sku"], ln["quantity"]) for ln in created["lines"]] == [("MUG", 2)]
    shipped_event = next(g["body"]["data"] for g in got if g["body"]["type"] == "order.shipped")
    assert shipped_event["shipment"]["carrier"] == "Delhivery"
    assert shipped_event["shipment"]["lines"] == [{"sku": "MUG", "quantity": 2}]

    # Every delivery is logged; nothing is pending.
    log = call(client, "get", "/webhooks/deliveries", staff).json()
    assert {d["status"] for d in log} == {"succeeded"} and len(log) == 4
    one = call(client, "get", f"/webhooks/deliveries/{log[0]['id']}", staff).json()
    assert one["payload"]["id"] == one["event_id"] and one["response_excerpt"] == "ok"

    # A resend is a new delivery of the same event (same id for the receiver's de-duplication).
    again = call(client, "post", f"/webhooks/deliveries/{log[0]['id']}/resend", staff)
    assert again.status_code == 201 and again.json()["event_id"] == log[0]["event_id"]
    flush(tenant_a)
    assert receiver["got"][-1]["body"]["id"] == log[0]["event_id"]


def test_failures_are_retried_with_back_off_then_given_up(
    client, shop, tenant_a, make_plan, receiver
) -> None:
    enable(tenant_a, make_plan)
    staff = shop["staff"]
    ep = make_endpoint(client, staff, ["product.updated"])
    receiver["answers"].extend(
        [500, sender.DeliveryFailed("No answer from the endpoint: timed out")]
    )
    r = call(client, "post", f"/catalog/products/{shop['product']['id']}/duplicate", staff)
    assert r.status_code == 201
    call(
        client,
        "post",
        "/catalog/products/bulk",
        staff,
        {"ids": [shop["product"]["id"]], "action": "draft"},
    )
    flush(tenant_a)

    with tenant_context(tenant_a.tenant):
        d = WebhookDelivery.objects.get()
        assert d.event.type == "product.updated" and d.status == "pending" and d.attempts == 1
        assert d.response_status == 500 and d.error == "The endpoint answered 500."
        wait = (d.next_attempt_at - d.last_attempt_at).total_seconds()
        assert 55 <= wait <= 65  # 1 minute

        # Not due yet: nothing is sent.
        assert services.send_due() == 0
        waits = []
        receiver["answers"].clear()
        receiver["answers"].extend([sender.DeliveryFailed("No answer: timed out")] + [503] * 10)
        for _ in range(7):
            WebhookDelivery.objects.filter(pk=d.pk).update(next_attempt_at=timezone.now())
            services.send_due()
            d.refresh_from_db()
            if d.next_attempt_at:
                waits.append(round((d.next_attempt_at - d.last_attempt_at).total_seconds()))
        assert d.status == "gave_up" and d.attempts == 8 and d.next_attempt_at is None
        assert waits == [300, 1800, 7200, 21600, 43200, 86400]
        endpoint = WebhookEndpoint.objects.get(pk=ep["id"])
        assert endpoint.is_active and endpoint.consecutive_failures == 8

    # A success resets the failure count.
    receiver["answers"].clear()
    t = call(client, "post", f"/webhooks/endpoints/{ep['id']}/test", staff).json()
    assert t["status"] == "succeeded"
    with tenant_context(tenant_a.tenant):
        assert WebhookEndpoint.objects.get(pk=ep["id"]).consecutive_failures == 0


def test_endpoint_is_disabled_after_twenty_failures_in_a_row(
    client, shop, tenant_a, make_plan, receiver, django_capture_on_commit_callbacks
) -> None:
    enable(tenant_a, make_plan)
    staff = shop["staff"]
    ep = make_endpoint(client, staff, ["product.updated"])
    with tenant_context(tenant_a.tenant):
        WebhookEndpoint.objects.filter(pk=ep["id"]).update(consecutive_failures=19)
    call(
        client,
        "post",
        "/catalog/products/bulk",
        staff,
        {"ids": [shop["product"]["id"]], "action": "draft"},
    )
    call(
        client,
        "post",
        "/catalog/products/bulk",
        staff,
        {"ids": [shop["product"]["id"]], "action": "activate"},
    )
    receiver["answers"].extend([500, 500])
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True), tenant_context(tenant_a.tenant):
        services.attempt(WebhookDelivery.objects.order_by("created_at").first().pk)
    with tenant_context(tenant_a.tenant):
        endpoint = WebhookEndpoint.objects.get(pk=ep["id"])
        assert not endpoint.is_active and "20 failed attempts" in endpoint.disabled_reason
        assert set(WebhookDelivery.objects.values_list("status", flat=True)) == {"gave_up"}
    assert len(mail.outbox) == 1 and URL in mail.outbox[0].body
    assert mail.outbox[0].to == ["owner@alpha.test"]

    # Disabled endpoints get nothing; enabling again resets the count.
    call(
        client,
        "post",
        "/catalog/products/bulk",
        staff,
        {"ids": [shop["product"]["id"]], "action": "draft"},
    )
    with tenant_context(tenant_a.tenant):
        assert WebhookDelivery.objects.filter(status="pending").count() == 0
    assert call(client, "post", f"/webhooks/endpoints/{ep['id']}/test", staff).status_code == 409
    on = call(client, "patch", f"/webhooks/endpoints/{ep['id']}", staff, {"is_active": True}).json()
    assert on["is_active"] and on["consecutive_failures"] == 0 and on["disabled_reason"] == ""


def test_product_and_low_stock_events(client, shop, tenant_a, make_plan, receiver) -> None:
    enable(tenant_a, make_plan)
    staff = shop["staff"]
    make_endpoint(client, staff, ["product.created", "stock.low"])
    p = make_product(
        client, staff, name="Bowl", status="draft", variants=[{"sku": "BOWL", "price": "300"}]
    )
    vid, loc = shop["variant"], shop["location"]["id"]

    def adjust(qty):
        r = call(
            client,
            "post",
            "/inventory/stock/adjust",
            staff,
            {
                "variant": vid,
                "location": loc,
                "quantity_change": qty,
                "reason": "found" if qty > 0 else "loss",
            },
        )
        assert r.status_code == 201, r.json()

    adjust(5)  # 10 available, above the threshold of 5
    adjust(-3)  # 7: still above
    adjust(-2)  # 5: crosses down -> one alert
    adjust(-1)  # 4: already low, no second alert
    adjust(6)  # 10: re-armed
    adjust(-6)  # 4: crosses again
    flush(tenant_a)
    got = [g["body"] for g in receiver["got"]]
    assert [g["type"] for g in got] == ["product.created", "stock.low", "stock.low"]
    assert got[0]["data"]["name"] == "Bowl" and got[0]["data"]["id"] == p["id"]
    assert got[0]["data"]["variants"][0]["sku"] == "BOWL"
    assert [
        (g["data"]["sku"], g["data"]["available"], g["data"]["threshold"]) for g in got[1:]
    ] == [
        ("MUG", 5, 5),
        ("MUG", 4, 5),
    ]


def test_events_follow_the_transaction_and_stores_are_isolated(
    client, shop, tenant_a, tenant_b, make_plan, receiver
) -> None:
    enable(tenant_a, make_plan)
    enable(tenant_b, make_plan, slug="bravo")
    make_endpoint(client, shop["staff"], ["product.updated"])

    with tenant_context(tenant_a.tenant):
        with pytest.raises(RuntimeError), transaction.atomic():
            events.emit("product.updated", lambda: {"id": "x"})
            assert WebhookEvent.objects.count() == 1
            raise RuntimeError("the change failed")
        assert WebhookEvent.objects.count() == 0  # rolled back with the change
        # Unknown events and unsubscribed ones write nothing.
        events.emit("order.eaten", lambda: {})
        events.emit("order.created", lambda: {})
        assert WebhookEvent.objects.count() == 0

    from .test_phase4_builder import owner

    bravo = owner(client, slug="bravo")
    assert call(client, "get", "/webhooks/endpoints", bravo, slug="bravo").json() == []
    alpha_ep = call(client, "get", "/webhooks/endpoints", shop["staff"]).json()[0]["id"]
    assert (
        call(client, "get", f"/webhooks/endpoints/{alpha_ep}", bravo, slug="bravo").status_code
        == 404
    )
    with tenant_context(tenant_b.tenant):
        assert WebhookEndpoint.objects.count() == 0


def test_once_only_markers_survive_pruning(client, shop, tenant_a, make_plan, receiver) -> None:
    enable(tenant_a, make_plan)
    make_endpoint(client, shop["staff"], ["order.paid", "product.updated"])
    with tenant_context(tenant_a.tenant):
        events.emit("order.paid", lambda: {"n": 1}, key="order.paid:1")
        events.emit("order.paid", lambda: {"n": 2}, key="order.paid:1")  # duplicate: ignored
        events.emit("product.updated", lambda: {"n": 3})
        assert WebhookEvent.objects.count() == 2
        services.send_due()
        old = timezone.now() - timedelta(days=31)
        WebhookEvent.objects.update(created_at=old)
        WebhookDelivery.objects.update(created_at=old)
    prune_webhook_events()
    with tenant_context(tenant_a.tenant):
        assert list(WebhookEvent.objects.values_list("key", "payload")) == [("order.paid:1", {})]
        assert WebhookDelivery.objects.count() == 0
        events.emit("order.paid", lambda: {"n": 4}, key="order.paid:1")
        assert WebhookEvent.objects.count() == 1  # still once only


def test_sender_refuses_private_addresses(monkeypatch) -> None:
    def resolve_to(address):
        return lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))]

    monkeypatch.setattr(socket, "getaddrinfo", resolve_to("127.0.0.1"))
    with pytest.raises(sender.TargetNotAllowed):
        sender.post("https://sneaky.example.com/x", b"{}", {})
    monkeypatch.setattr(socket, "getaddrinfo", resolve_to("169.254.169.254"))
    with pytest.raises(sender.TargetNotAllowed):
        sender.post("https://metadata.example.com/x", b"{}", {})

    # A public address is used as resolved (the connection is pinned to it).
    seen = {}

    def connect(address, timeout):
        seen["address"] = address
        raise OSError("connection refused")

    monkeypatch.setattr(socket, "getaddrinfo", resolve_to("93.184.216.34"))
    monkeypatch.setattr(socket, "create_connection", connect)
    with pytest.raises(sender.DeliveryFailed):
        sender.post("https://hooks.example.com/x", b"{}", {})
    assert seen["address"] == ("93.184.216.34", 443)
