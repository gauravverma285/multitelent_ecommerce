"""Phase 13 step 6: couriers in fulfilment.

Booking, labels, pickups, tracking (push and polling), cancelling, failed deliveries, parcels
returned to the store, checkout rates and marketplace sellers, against the Shiprocket and
Delhivery drivers. No provider is called: ``http.send`` answers with the examples from their
documentation (tests/fixtures/shiprocket, tests/fixtures/delhivery).
"""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import json
from decimal import Decimal

import pytest

from apps.integrations import http
from apps.orders.models import Shipment
from core.tenant_context import tenant_context

from .conftest import host
from .test_phase5_catalog import call
from .test_phase8_orders import add, checkout, customer, on_hand, shop, store  # noqa: F401
from .test_phase9_marketplace import market, onboard, seller_call, seller_product  # noqa: F401
from .test_phase13_couriers import account_body as sr_body
from .test_phase13_couriers import doc as sr_doc
from .test_phase13_couriers import enable, paths, shiprocket  # noqa: F401
from .test_phase13_delhivery import account_body as dl_body
from .test_phase13_delhivery import delhivery  # noqa: F401
from .test_phase13_delhivery import doc as dl_doc

pytestmark = pytest.mark.django_db


def active_account(client, staff, body, seller=False):
    """Connect, test and enable a courier account; returns it (with its callback token)."""
    do = seller_call if seller else call
    r = do(client, "post", "/integrations/accounts", staff, body)
    assert r.status_code == 201, r.json()
    aid = r.json()["id"]
    tested = do(client, "post", f"/integrations/accounts/{aid}/test", staff).json()
    assert tested["last_check_ok"] is True, tested
    on = do(client, "patch", f"/integrations/accounts/{aid}", staff, {"enabled": True})
    assert on.status_code == 200 and on.json()["status"] == "active", on.json()
    return on.json()


def cod_order(client, make_customer, tenant, variant, qty=3, email="buyer@example.com"):
    token = customer(client, make_customer, tenant, email)
    add(client, token, variant, qty)
    r = checkout(client, token)
    assert r.status_code == 201, r.json()
    return token, r.json()["order"]


def push(client, token, body, slug="alpha"):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return client.generic(
        "POST",
        "/api/v1/store/courier-updates",
        raw,
        content_type="application/json",
        HTTP_HOST=host(slug),
        HTTP_X_API_KEY=token,
    )


# ---------------------------------------------------------------------------
# Booking, label, push updates, polling, delivery
# ---------------------------------------------------------------------------
def test_book_a_courier_and_follow_it_to_delivery(
    client, shop, tenant_a, make_customer, make_plan, shiprocket
):
    staff = shop["staff"]
    enable(tenant_a, make_plan)
    acc = active_account(client, staff, sr_body())
    token, order = cod_order(client, make_customer, tenant_a, shop["variant"])
    oid = order["id"]
    assert order["total"] == "800.00"  # 3 x 250 + the flat 50 fee
    shiprocket.sent.clear()

    # Rates for this order's parcel: the account's default weight (the mug has none), COD.
    q = call(client, "post", f"/orders/{oid}/courier-rates", staff, {"account": acc["id"]})
    assert q.status_code == 200, q.json()
    quote = q.json()
    assert quote["cod_amount"] == "800.00" and quote["value"] == "800.00"
    assert quote["parcel"] == {"weight_g": 400, "length_cm": 20, "width_cm": 15, "height_cm": 10}
    assert [r["code"] for r in quote["rates"]] == ["43", "225", "19"]
    sent = shiprocket.sent[-1]["query"]
    assert (sent["delivery_postcode"], sent["cod"], sent["declared_value"]) == (
        "560001",
        "1",
        "800",
    )
    bad = call(client, "post", f"/orders/{oid}/courier-rates", staff, {"account": "nope"})
    assert bad.status_code == 400 and "account" in bad.json()["fields"]

    # Book the cheapest: the courier collects everything owed, shipping included.
    shiprocket.sent.clear()
    r = call(
        client,
        "post",
        f"/orders/{oid}/courier",
        staff,
        {"account": acc["id"], "courier_code": "43", "charge": "54.00", "weight_g": 900},
    )
    assert r.status_code == 201, r.json()
    detail = r.json()
    assert detail["status"] == "shipped"
    s = detail["shipments"][0]
    assert (s["status"], s["status_label"], s["is_courier"]) == (
        "pending_pickup",
        "Awaiting pickup",
        True,
    )
    assert (s["carrier"], s["tracking_number"]) == ("Amazon Surface", "321055706540")
    assert (s["cod_amount"], s["courier_charge"], s["provider"]) == (
        "800.00",
        "54.00",
        "shiprocket",
    )
    assert s["pickup_scheduled_for"] is not None  # Shiprocket schedules it with the AWB
    assert s["pickup_location"] == "Casa Moderna"
    created = shiprocket.sent[0]["json"]
    assert created["order_id"] == f"{order['number']}-S1"
    assert (created["payment_method"], created["sub_total"]) == ("COD", "750.00")
    assert created["shipping_charges"] == "50.00" and created["weight"] == "0.9"
    assert paths(shiprocket.sent) == [
        ("POST", "orders/create/adhoc"),
        ("POST", "courier/assign/awb"),
    ]  # no separate pickup request: Shiprocket already scheduled one
    assert any(
        "booked with Amazon Surface, AWB 321055706540" in e["message"] for e in detail["events"]
    )

    # The courier's label is fetched once.
    sid = s["id"]
    first = call(client, "post", f"/orders/{oid}/shipments/{sid}/courier-label", staff).json()
    assert first["url"].endswith(".pdf")
    shiprocket.sent.clear()
    again = call(client, "post", f"/orders/{oid}/shipments/{sid}/courier-label", staff).json()
    assert again == first and shiprocket.sent == []

    # Push updates: authenticated by the account's token; unknown parcels are acknowledged.
    hook = json.loads(sr_doc("webhook"))
    assert push(client, "wrong-token", hook).status_code == 401
    assert push(client, acc["callback_token"], hook).json() == {"result": "ignored"}
    hook["awb"] = "321055706540"
    assert push(client, acc["callback_token"], hook).json() == {"result": "applied"}
    assert push(client, acc["callback_token"], hook).json() == {"result": "applied"}  # repeat
    assert push(client, acc["callback_token"], b"not json").status_code == 400
    detail = call(client, "get", f"/orders/{oid}", staff).json()
    s = detail["shipments"][0]
    assert s["status"] == "in_transit" and s["provider_status"] == "IN TRANSIT"
    assert len(s["tracking"]) == len(hook["scans"])  # the repeat stored nothing twice
    assert any(e["message"] == f"Shipment {s['number']} is on its way." for e in detail["events"])
    calls = call(client, "get", f"/integrations/accounts/{acc['id']}/calls", staff).json()
    incoming = [c for c in calls if c["direction"] == "in"]
    assert incoming and incoming[0]["path"] == "/api/v1/store/courier-updates"

    # Polling: Shiprocket's tracking example is a delivered parcel; the order is delivered and
    # the cash collected.
    r = call(client, "post", f"/orders/{oid}/shipments/{sid}/track", staff)
    assert r.status_code == 200, r.json()
    assert r.json()["status"] == "delivered" and r.json()["payment_status"] == "paid"
    assert r.json()["shipments"][0]["status"] == "delivered"

    # A final status never changes again.
    hook.update(shipment_status_id=18, shipment_status="IN TRANSIT")
    push(client, acc["callback_token"], hook)
    assert call(client, "get", f"/orders/{oid}", staff).json()["shipments"][0]["status"] == (
        "delivered"
    )

    # The customer sees the courier's scans, never staff notes.
    mine = store(client, "get", f"/account/orders/{order['number']}", token).json()
    shown = mine["shipments"][0]
    assert shown["status_label"] == "Delivered" and shown["tracking"]
    assert {"at", "location", "text"} == set(shown["tracking"][0])
    assert "courier_account" not in shown and "cod_amount" not in shown


def test_cancel_a_booking_before_pickup_and_book_again(
    client, shop, tenant_a, make_customer, make_plan, shiprocket
):
    staff = shop["staff"]
    enable(tenant_a, make_plan)
    acc = active_account(client, staff, sr_body())
    _, order = cod_order(client, make_customer, tenant_a, shop["variant"], qty=2)
    oid = order["id"]

    # The courier refuses: nothing is shipped and the half-made Shiprocket order is cancelled.
    shiprocket.replies["courier/assign/awb"] = [(422, sr_doc("assign_awb_422"))]
    refused = call(client, "post", f"/orders/{oid}/courier", staff, {"account": acc["id"]})
    assert refused.status_code == 422 and "shipment id field" in refused.json()["detail"]
    detail = call(client, "get", f"/orders/{oid}", staff).json()
    assert detail["shipments"] == [] and detail["status"] == "confirmed"

    booked = call(client, "post", f"/orders/{oid}/courier", staff, {"account": acc["id"]}).json()
    s = booked["shipments"][0]
    assert s["number"].endswith("-S1") and booked["lines"][0]["shipped_quantity"] == 2
    # Nothing left to ship now.
    again = call(client, "post", f"/orders/{oid}/courier", staff, {"account": acc["id"]})
    assert again.status_code == 409  # the order is shipped

    shiprocket.sent.clear()
    r = call(client, "post", f"/orders/{oid}/shipments/{s['id']}/courier-cancel", staff)
    assert r.status_code == 200, r.json()
    assert shiprocket.sent[-1]["json"] == {"awbs": ["321055706540"]}
    detail = r.json()
    assert detail["shipments"][0]["status"] == "cancelled"
    assert detail["status"] == "packed" and detail["lines"][0]["shipped_quantity"] == 0
    assert any(e["message"] == f"Shipment {s['number']} cancelled." for e in detail["events"])

    # Booked again under a new reference (Shiprocket refuses reused ones).
    shiprocket.sent.clear()
    rebooked = call(client, "post", f"/orders/{oid}/courier", staff, {"account": acc["id"]}).json()
    assert rebooked["shipments"][1]["number"].endswith("-S2")
    assert shiprocket.sent[0]["json"]["order_id"].endswith("-S2")

    # Once collected, a booking cannot be cancelled here.
    hook = json.loads(sr_doc("webhook")) | {"awb": "321055706540"}
    push(client, acc["callback_token"], hook)
    s2 = call(client, "get", f"/orders/{oid}", staff).json()["shipments"][1]
    assert s2["status"] == "in_transit"
    late = call(client, "post", f"/orders/{oid}/shipments/{s2['id']}/courier-cancel", staff)
    assert late.status_code == 409


# ---------------------------------------------------------------------------
# Failed deliveries and parcels returned to the store (Delhivery)
# ---------------------------------------------------------------------------
def dl_scan(awb, hour, status, status_type, code="", text=""):
    """One Delhivery push scan (the documented sample, with these values)."""
    body = json.loads(dl_doc("webhook"))
    body["Shipment"].update(AWB=awb, NSLCode=code)
    body["Shipment"]["Status"].update(
        Status=status,
        StatusType=status_type,
        Instructions=text or status,
        StatusDateTime=f"2026-12-17T{hour:02d}:00:00",
    )
    return body


def test_failed_delivery_reattempt_return_and_restock(
    client, shop, tenant_a, make_customer, make_plan, delhivery
):
    staff = shop["staff"]
    enable(tenant_a, make_plan)
    settings = {**dl_body()["settings"], "pickup_postcode": "110017"}
    acc = active_account(client, staff, dl_body(settings=settings))
    _, order = cod_order(client, make_customer, tenant_a, shop["variant"], qty=2)
    oid = order["id"]
    assert on_hand(tenant_a, shop["variant"]) == 3

    r = call(
        client, "post", f"/orders/{oid}/courier", staff, {"account": acc["id"], "courier_code": "S"}
    )
    assert r.status_code == 201, r.json()
    s = r.json()["shipments"][0]
    awb = s["tracking_number"]
    assert (s["carrier"], awb, s["cod_amount"]) == ("Delhivery Surface", "435510001503", "550.00")
    # Delhivery needs a separate pickup request: made straight away for the warehouse.
    assert paths_dl(delhivery.sent)[-2:] == [
        ("POST", "/api/cmu/create.json"),
        ("POST", "/fm/request/new/"),
    ]
    assert r.json()["shipments"][0]["pickup_scheduled_for"] is not None
    assert delhivery.sent[-1]["body"]["pickup_location"] == "Casa Moderna WH"

    # Picked up, then a failed attempt (an NDR code): it is listed as a delivery problem.
    token = acc["callback_token"]
    push(client, token, dl_scan(awb, 9, "In Transit", "UD", "X-PPOM", "Shipment picked up"))
    push(client, token, dl_scan(awb, 11, "Pending", "UD", "EOD-11", "Consignee unavailable"))
    problems = call(client, "get", "/orders/delivery-problems", staff).json()
    assert [(p["number"], p["status"], p["reason"]) for p in problems] == [
        (s["number"], "delivery_failed", "Consignee unavailable")
    ]

    # Ask for another attempt.
    bad = call(client, "post", f"/orders/{oid}/shipments/{s['id']}/ndr", staff, {"action": "later"})
    assert bad.status_code == 400
    r = call(
        client,
        "post",
        f"/orders/{oid}/shipments/{s['id']}/ndr",
        staff,
        {"action": "reattempt", "comment": "Customer home after 6 pm"},
    )
    assert r.status_code == 200, r.json()
    assert delhivery.sent[-1]["body"] == {"data": [{"waybill": awb, "act": "RE-ATTEMPT"}]}
    shipment = r.json()["shipments"][0]
    assert shipment["staff_notes"][0]["text"] == (
        "Asked the courier to deliver again: Customer home after 6 pm."
    )
    assert all(t["text"] != shipment["staff_notes"][0]["text"] for t in shipment["tracking"])

    # It fails again and is returned to the store.
    push(client, token, dl_scan(awb, 13, "Pending", "UD", "EOD-74", "Refused by customer"))
    r = call(client, "post", f"/orders/{oid}/shipments/{s['id']}/ndr", staff, {"action": "return"})
    assert delhivery.sent[-1]["body"] == {"waybill": awb, "cancellation": "true"}
    push(client, token, dl_scan(awb, 15, "In Transit", "RT", "", "Returning"))
    push(client, token, dl_scan(awb, 17, "RTO", "DL", "", "Returned to origin"))
    detail = call(client, "get", f"/orders/{oid}", staff).json()
    assert detail["shipments"][0]["status"] == "rto_delivered"
    assert detail["status"] == "shipped"  # nothing was delivered

    early = call(
        client, "post", f"/orders/{oid}/shipments/{s['id']}/ndr", staff, {"action": "return"}
    )
    assert early.status_code == 409

    # Received back: restocked, counted as returned, and off the problem list.
    r = call(
        client, "post", f"/orders/{oid}/shipments/{s['id']}/received-back", staff, {"restock": True}
    )
    assert r.status_code == 200, r.json()
    assert r.json()["status"] == "returned" and r.json()["lines"][0]["returned_quantity"] == 2
    assert r.json()["shipments"][0]["rto_received_at"] is not None
    assert on_hand(tenant_a, shop["variant"]) == 5
    assert call(client, "get", "/orders/delivery-problems", staff).json() == []
    twice = call(client, "post", f"/orders/{oid}/shipments/{s['id']}/received-back", staff, {})
    assert twice.status_code == 409


def paths_dl(sent):
    return [(s["method"], s["path"]) for s in sent]


# ---------------------------------------------------------------------------
# Checkout rates
# ---------------------------------------------------------------------------
def test_checkout_uses_the_courier_rate_and_falls_back_to_the_flat_fee(
    client, shop, tenant_a, make_customer, make_plan, shiprocket, monkeypatch
):
    staff = shop["staff"]
    call(
        client,
        "post",
        "/inventory/stock/adjust",
        staff,
        {
            "variant": shop["variant"],
            "location": shop["location"]["id"],
            "quantity_change": 10,
            "reason": "found",
        },
    )
    enable(tenant_a, make_plan)
    acc = active_account(client, staff, sr_body())
    url = "/integrations/courier-settings"
    s = call(client, "get", url, staff).json()
    assert s["rates_at_checkout"] is False and s["default_account"] is None
    assert s["callback_url_path"] == "/api/v1/store/courier-updates"
    no_account = call(client, "patch", url, staff, {"rates_at_checkout": True})
    assert no_account.status_code == 400 and "default_account" in no_account.json()["fields"]
    s = call(
        client,
        "patch",
        url,
        staff,
        {
            "default_account": acc["id"],
            "rates_at_checkout": True,
            "checkout_pick": "cheapest",
            "checkout_margin": "10.00",
        },
    )
    assert s.status_code == 200, s.json()

    timeouts = []
    original = http.send

    def timed(method, url, *, headers, body, timeout):
        timeouts.append(timeout)
        return original(method, url, headers=headers, body=body, timeout=timeout)

    monkeypatch.setattr(http, "send", timed)

    # The cheapest courier (54.00) plus the store's margin replaces the flat 50.
    _, order = cod_order(client, make_customer, tenant_a, shop["variant"], qty=1)
    assert order["shipping_total"] == "64.00" and order["total"] == "314.00"
    assert timeouts and max(timeouts) <= 5.0  # checkout never waits long on a courier

    # The courier fails: the flat fee, and checkout still works.
    shiprocket.replies["courier/serviceability/"] = [(500, b"{}")]
    token = customer(client, make_customer, tenant_a, "late@example.com")
    add(client, token, shop["variant"], 1)
    r = checkout(client, token, address={**_addr(), "postal_code": "400001"})
    assert r.status_code == 201, r.json()
    assert r.json()["order"]["shipping_total"] == "50.00"

    # Free above the store's threshold still applies.
    token = customer(client, make_customer, tenant_a, "big@example.com")
    add(client, token, shop["variant"], 4)
    assert checkout(client, token).json()["order"]["shipping_total"] == "0.00"

    # Off: the flat fee, and no courier is asked.
    call(client, "patch", url, staff, {"rates_at_checkout": False})
    timeouts.clear()
    token = customer(client, make_customer, tenant_a, "off@example.com")
    add(client, token, shop["variant"], 1)
    assert checkout(client, token).json()["order"]["shipping_total"] == "50.00"
    assert timeouts == []


def _addr():
    from .test_phase8_orders import ADDRESS

    return dict(ADDRESS)


# ---------------------------------------------------------------------------
# Marketplace sellers
# ---------------------------------------------------------------------------
def test_sellers_book_with_their_own_or_the_store_account(
    client, market, tenant_a, make_customer, make_plan, shiprocket
):
    enable(tenant_a, make_plan, modules=("multivendor", "couriers"), name="couriers-market")
    staff = market["staff"]
    seller = onboard(client, staff, tenant_a)
    st = seller["token"]
    pa = seller_product(client, st)
    call(client, "post", f"/marketplace/product-approvals/{pa['id']}/approve", staff)
    token = customer(client, make_customer, tenant_a)
    add(client, token, market["variant"], 1)
    add(client, token, pa["variants"][0]["id"], 1)
    order = checkout(client, token).json()["order"]
    so = call(client, "get", "/marketplace/seller-orders", staff).json()["results"][0]
    seller_call(client, "post", f"/orders/{so['id']}/accept", st)

    assert seller_call(client, "get", "/orders/courier-options", st).json() == []
    store_acc = active_account(client, staff, sr_body())
    call(
        client,
        "patch",
        "/integrations/courier-settings",
        staff,
        {"default_account": store_acc["id"], "sellers_may_use_store_courier": True},
    )
    options = seller_call(client, "get", "/orders/courier-options", st).json()
    assert options == [
        {
            "account": "store",
            "label": "Store account (Shiprocket)",
            "provider": "shiprocket",
            "ready": False,
            "note": "The store has not set your pickup location in its courier account yet.",
        }
    ]
    early = seller_call(client, "post", f"/orders/{so['id']}/courier", st, {"account": "store"})
    assert early.status_code == 409 and "pickup location" in early.json()["detail"]

    # The store names the seller's pickup location in its Shiprocket account.
    bad = call(
        client,
        "post",
        f"/marketplace/sellers/{seller['id']}/courier-pickup",
        staff,
        {"courier_pickup_location": "Craft House", "courier_pickup_postcode": "12"},
    )
    assert bad.status_code == 400
    ok = call(
        client,
        "post",
        f"/marketplace/sellers/{seller['id']}/courier-pickup",
        staff,
        {"courier_pickup_location": "Craft House", "courier_pickup_postcode": "570001"},
    )
    assert ok.json()["courier_pickup_location"] == "Craft House"

    # Rates for the seller's parcel only, from their pickup PIN, COD for their item.
    shiprocket.sent.clear()
    q = seller_call(client, "post", f"/orders/{so['id']}/courier-rates", st, {"account": "store"})
    assert q.status_code == 200, q.json()
    assert q.json()["cod_amount"] == "1000.00" and q.json()["rates"]
    assert shiprocket.sent[-1]["query"]["pickup_postcode"] == "570001"

    shiprocket.sent.clear()
    r = seller_call(client, "post", f"/orders/{so['id']}/courier", st, {"account": "store"})
    assert r.status_code == 200, r.json()
    assert r.json()["status"] == "dispatched"
    tracking = r.json()["tracking"]
    assert tracking["is_courier"] is True and tracking["status"] == "pending_pickup"
    assert tracking["cod_amount"] == "1000.00"  # only the seller's item; the store ships the rest
    created = shiprocket.sent[0]["json"]
    assert created["pickup_location"] == "Craft House"
    assert [i["sku"] for i in created["order_items"]] == ["VAS-S"]
    detail = call(client, "get", f"/orders/{order['id']}", staff).json()
    assert detail["status"] == "partially_fulfilled"
    assert detail["shipments"][0]["pickup_location"] == "Craft House"

    # The seller app opens the courier's label.
    label = seller_call(client, "post", f"/orders/{so['id']}/courier-label", st)
    assert label.status_code == 200 and label.json()["url"].endswith(".pdf")

    # The seller cancels before pickup: their order is packed again.
    r = seller_call(client, "post", f"/orders/{so['id']}/courier-cancel", st)
    assert r.status_code == 200, r.json()
    assert r.json()["status"] == "packed" and r.json()["tracking"] is None

    # With their own account, they book from their own pickup location.
    own = active_account(
        client, st, sr_body(settings={"pickup_location": "Casa Moderna"}), seller=True
    )
    options = seller_call(client, "get", "/orders/courier-options", st).json()
    assert [o["account"] for o in options] == [own["id"], "store"]
    other = seller_call(
        client, "post", f"/orders/{so['id']}/courier", st, {"account": store_acc["id"]}
    )
    assert other.status_code == 400  # the store's account only through "store"
    r = seller_call(client, "post", f"/orders/{so['id']}/courier", st, {"account": own["id"]})
    assert r.status_code == 200, r.json()
    with tenant_context(tenant_a.tenant):
        shipment = Shipment.objects.get(tracking_number="321055706540", cancelled_at__isnull=True)
        assert str(shipment.courier_account_id) == own["id"]


# ---------------------------------------------------------------------------
# Polling task and isolation
# ---------------------------------------------------------------------------
def test_polling_task_and_store_isolation(
    client, shop, tenant_a, tenant_b, make_customer, make_plan, shiprocket
):
    from apps.orders.tasks import track_courier_shipments

    staff = shop["staff"]
    enable(tenant_a, make_plan)
    acc = active_account(client, staff, sr_body())
    _, order = cod_order(client, make_customer, tenant_a, shop["variant"], qty=1)
    call(client, "post", f"/orders/{order['id']}/courier", staff, {"account": acc["id"]})

    shiprocket.sent.clear()
    assert track_courier_shipments() == 1
    assert [p for p in paths(shiprocket.sent) if p[1].startswith("courier/track")] == [
        ("GET", "courier/track/awb/321055706540")
    ]
    assert call(client, "get", f"/orders/{order['id']}", staff).json()["status"] == "delivered"
    shiprocket.sent.clear()
    assert track_courier_shipments() == 0  # delivered: no longer polled
    assert shiprocket.sent == []

    # Another store's domain does not know this account's token.
    hook = json.loads(sr_doc("webhook")) | {"awb": "321055706540"}
    assert push(client, acc["callback_token"], hook, slug="bravo").status_code == 401
    with tenant_context(tenant_b.tenant):
        assert Shipment.objects.count() == 0


def test_checkout_picks_the_cheapest_or_the_fastest():
    from apps.integrations.couriers.base import CourierRate
    from apps.orders.courier import _pick

    rates = [
        CourierRate("a", "Slow", Decimal("40"), Decimal("0"), 7),
        CourierRate("b", "Fast", Decimal("90"), Decimal("0"), 2),
        CourierRate("c", "Unknown", Decimal("35"), Decimal("0"), None),
    ]
    assert _pick(rates, "cheapest").code == "c"
    assert _pick(rates, "fastest").code == "b"
    assert _pick([], "cheapest") is None
