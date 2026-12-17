"""Phase 13 step 4: courier interface and the Shiprocket driver (module ``couriers``).

Shiprocket is never called: ``http.send`` is replaced by a router that answers with the response
examples from Shiprocket's API documentation (tests/fixtures/shiprocket).
"""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import json
import time
import urllib.parse
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.integrations import http, services
from apps.integrations.couriers import base
from apps.integrations.couriers.base import Address, BookingRequest, Item, Parcel
from apps.integrations.couriers.services import parcel_for
from apps.integrations.couriers.shiprocket import BASE, DRIVER, STATUS
from apps.integrations.models import IntegrationAccount
from core.tenant_context import tenant_context

from .test_phase5_catalog import call, make_product, owner, product_payload
from .test_phase8_orders import shop  # noqa: F401
from .test_phase9_marketplace import market, onboard, seller_call  # noqa: F401

pytestmark = pytest.mark.django_db
FIX = Path(__file__).parent / "fixtures" / "shiprocket"
PASSWORD = "Api-User-Pass-4821"


def doc(name: str) -> bytes:
    return (FIX / f"{name}.json").read_bytes()


def enable(tenant, make_plan, modules=("couriers",), name="couriers"):
    from apps.modules.services import set_module_enabled
    from apps.subscriptions.services import assign_plan

    assign_plan(tenant.tenant, make_plan(name, modules=modules))
    with tenant_context(tenant.tenant):
        for code in modules:
            set_module_enabled(code, True)


@pytest.fixture
def shiprocket(monkeypatch):
    """Answers like Shiprocket, from the documentation's examples. ``replies`` overrides one
    path with a queue of (status, body) answers; every request is recorded in ``sent``."""
    sent: list[dict] = []
    replies: dict[str, list[tuple[int, bytes]]] = {}
    login = {"count": 0}
    standard = {
        ("POST", "auth/login"): None,
        ("GET", "settings/company/pickup"): (200, doc("pickup_locations")),
        ("GET", "account/details/wallet-balance"): (200, doc("wallet")),
        ("GET", "courier/serviceability/"): (200, doc("serviceability")),
        ("POST", "orders/create/adhoc"): (200, doc("order_adhoc")),
        ("POST", "courier/assign/awb"): (200, doc("assign_awb")),
        ("POST", "courier/generate/pickup"): (200, doc("pickup")),
        ("POST", "courier/generate/label"): (200, doc("label")),
        ("POST", "orders/cancel/shipment/awbs"): (200, doc("cancel_awbs")),
        ("POST", "orders/cancel"): (204, b""),
    }

    def fake_send(method, url, *, headers, body, timeout):
        parts = urllib.parse.urlsplit(url)
        assert url.startswith(BASE + "/"), url
        path = parts.path.removeprefix("/v1/external/")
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
        if path == "auth/login":
            login["count"] += 1
            return http.HttpResponse(200, json.dumps({"token": f"tok-{login['count']}"}).encode())
        if path.startswith("courier/track/awb/"):
            return http.HttpResponse(200, doc("track_awb"))
        if path.startswith("ndr/"):
            return http.HttpResponse(202, doc("ndr_action"))
        status, payload = standard[(method, path)]
        return http.HttpResponse(status, payload)

    monkeypatch.setattr(http, "send", fake_send)
    return SimpleNamespace(sent=sent, replies=replies, login=login)


def account_body(**over):
    return {
        "provider": "shiprocket",
        "mode": "live",
        "label": "Shiprocket",
        "credentials": {"email": "api-user@alpha.test", "password": PASSWORD},
        "settings": {"pickup_location": "Casa Moderna", "default_weight_g": 400},
        **over,
    }


def connect(client, tok, **over):
    r = call(client, "post", "/integrations/accounts", tok, account_body(**over))
    assert r.status_code == 201, r.json()
    return r.json()


def paths(sent):
    return [(s["method"], s["path"]) for s in sent]


# ---------------------------------------------------------------------------
# Account: offered with the module, signs in, finds the pickup location
# ---------------------------------------------------------------------------
def test_shiprocket_is_offered_with_the_module_and_checks_the_keys(
    client, tenant_a, make_plan, shiprocket
):
    tok = owner(client)
    codes = {p["code"] for p in call(client, "get", "/integrations/providers", tok).json()}
    assert "shiprocket" not in codes  # module off
    off = call(client, "post", "/integrations/accounts", tok, account_body())
    assert off.status_code == 400 and "provider" in off.json()["fields"]

    enable(tenant_a, make_plan)
    providers = call(client, "get", "/integrations/providers", tok).json()
    sr = next(p for p in providers if p["code"] == "shiprocket")
    assert sr["kind"] == "courier" and sr["modes"] == ["live"] and sr["sellers"] is True
    assert [f["name"] for f in sr["credentials"]] == ["email", "password"]
    assert sr["settings"][0]["name"] == "pickup_location"
    assert any("no test mode" in n for n in sr["setup_notes"])

    acc = connect(client, tok)
    aid = acc["id"]
    assert PASSWORD not in json.dumps(acc)

    checked = call(client, "post", f"/integrations/accounts/{aid}/test", tok).json()
    assert checked["last_check_ok"] is True, checked
    assert checked["last_check_message"] == (
        "Signed in as api-user@alpha.test. Pickup location “Casa Moderna” (PIN 122003). "
        "Wallet balance ₹-291539.83."
    )
    login = shiprocket.sent[0]
    assert (login["method"], login["path"]) == ("POST", "auth/login")
    assert login["json"] == {"email": "api-user@alpha.test", "password": PASSWORD}
    assert shiprocket.sent[1]["headers"]["Authorization"] == "Bearer tok-1"
    with tenant_context(tenant_a.tenant):
        stored = IntegrationAccount.objects.get(pk=aid)
        assert "tok-1" not in stored.credentials_enc  # the cached token is encrypted too
        conn = services.connection(stored)
        assert conn.cache("token")["token"] == "tok-1"
        assert conn.cache("token")["expires"] > time.time() + 9 * 24 * 3600
        assert conn.cache("pickup") == {"name": "Casa Moderna", "pin": "122003"}
    # The call log never holds the password or the token.
    calls = call(client, "get", f"/integrations/accounts/{aid}/calls", tok).json()
    assert PASSWORD not in str(calls) and "tok-1" not in str(calls)

    # A pickup nickname Shiprocket does not have is named in the message, with the real ones.
    call(
        client,
        "patch",
        f"/integrations/accounts/{aid}",
        tok,
        {"settings": {"pickup_location": "Godown 2"}},
    )
    bad = call(client, "post", f"/integrations/accounts/{aid}/test", tok).json()
    assert bad["last_check_ok"] is False
    assert bad["last_check_message"] == (
        "Shiprocket has no pickup location named “Godown 2”. Locations: Casa Moderna."
    )

    # Wrong API user: a clear message about which login to use.
    shiprocket.replies["auth/login"] = [(401, b'{"message": "Invalid email and password"}')]
    wrong = call(client, "post", f"/integrations/accounts/{aid}/test", tok).json()
    assert wrong["last_check_ok"] is False
    assert "rejected the API user's email or password" in wrong["last_check_message"]


def test_check_rates_uses_the_pickup_pin_and_the_cached_token(
    client, tenant_a, make_plan, shiprocket
):
    tok = owner(client)
    enable(tenant_a, make_plan)
    aid = connect(client, tok)["id"]
    url = f"/integrations/accounts/{aid}/rates"
    early = call(client, "post", url, tok, {"delivery_postcode": "560060"})
    assert early.status_code == 409 and early.json()["code"] == "not_tested"
    call(client, "post", f"/integrations/accounts/{aid}/test", tok)
    shiprocket.sent.clear()

    bad = call(client, "post", url, tok, {"delivery_postcode": "12345", "weight_g": 0})
    assert bad.status_code == 400
    assert set(bad.json()["fields"]) == {"delivery_postcode", "weight_g"}
    assert shiprocket.sent == []

    r = call(
        client,
        "post",
        url,
        tok,
        {"delivery_postcode": "560060", "cod": True, "value": "1499.50", "length_cm": 30},
    )
    assert r.status_code == 200, r.json()
    assert r.json() == [
        {
            "code": "43",
            "name": "Delhivery Surface",
            "charge": "54.00",
            "cod_charge": "0.00",
            "estimated_days": 4,
            "etd": "Jul 01, 2024",
        },
        {
            "code": "225",
            "name": "India Post-Business Parcel Surface Prepaid",
            "charge": "123.90",
            "cod_charge": "0.00",
            "estimated_days": 8,
            "etd": "Jul 05, 2024",
        },
        {
            "code": "19",
            "name": "Ecom Express Surface 2kg",
            "charge": "150.12",
            "cod_charge": "0.00",
            "estimated_days": 6,
            "etd": "Jul 03, 2024",
        },
    ]
    # No new sign-in, no pickup lookup: the cached token and PIN are reused.
    assert paths(shiprocket.sent) == [("GET", "courier/serviceability/")]
    q = shiprocket.sent[0]["query"]
    assert q == {
        "pickup_postcode": "122003",
        "delivery_postcode": "560060",
        "cod": "1",
        "weight": "0.4",  # the account's default weight, in kg
        "length": "30",
        "breadth": "15",
        "height": "10",
        "declared_value": "1500",
    }

    # Shiprocket's validation messages reach staff.
    shiprocket.replies["courier/serviceability/"] = [(422, doc("serviceability_422"))]
    refused = call(client, "post", url, tok, {"delivery_postcode": "560060"})
    assert refused.status_code == 422
    assert refused.json()["detail"].startswith(
        "Shiprocket could not check couriers for this PIN code: "
        "The weight field is required when order id is not present."
    )

    # An expired token: sign in again once and retry.
    shiprocket.sent.clear()
    shiprocket.replies["courier/serviceability/"] = [(401, b'{"message": "Token expired"}')]
    again = call(client, "post", url, tok, {"delivery_postcode": "560060"})
    assert again.status_code == 200 and len(again.json()) == 3
    assert paths(shiprocket.sent) == [
        ("GET", "courier/serviceability/"),
        ("POST", "auth/login"),
        ("GET", "courier/serviceability/"),
    ]
    assert shiprocket.sent[-1]["headers"]["Authorization"] == "Bearer tok-2"

    # Unreachable: a 502 with the reason, not a crash.
    def down(*a, **k):
        raise http.ProviderUnreachable("Could not reach the provider: timed out")

    import apps.integrations.http as module

    original = module.send
    module.send = down
    try:
        r = call(client, "post", url, tok, {"delivery_postcode": "560060"})
    finally:
        module.send = original
    assert r.status_code == 502 and "timed out" in r.json()["detail"]


def test_sellers_check_rates_on_their_own_account_only(
    client, market, tenant_a, make_plan, shiprocket
):
    enable(tenant_a, make_plan, modules=("multivendor", "couriers"), name="couriers-market")
    staff = market["staff"]
    seller = onboard(client, staff, tenant_a)["token"]
    store_acc = connect(client, staff)
    r = seller_call(client, "post", "/integrations/accounts", seller, account_body())
    assert r.status_code == 201, r.json()
    sid = r.json()["id"]
    assert seller_call(client, "post", f"/integrations/accounts/{sid}/test", seller).json()[
        "last_check_ok"
    ]
    ok = seller_call(
        client,
        "post",
        f"/integrations/accounts/{sid}/rates",
        seller,
        {"delivery_postcode": "560060"},
    )
    assert ok.status_code == 200 and len(ok.json()) == 3
    other = seller_call(
        client,
        "post",
        f"/integrations/accounts/{store_acc['id']}/rates",
        seller,
        {"delivery_postcode": "560060"},
    )
    assert other.status_code == 404


# ---------------------------------------------------------------------------
# Driver calls, against the documentation's examples
# ---------------------------------------------------------------------------
def _conn(client, tenant_a, make_plan):
    tok = owner(client)
    enable(tenant_a, make_plan)
    aid = connect(client, tok)["id"]
    call(client, "post", f"/integrations/accounts/{aid}/test", tok)
    account = IntegrationAccount.objects.get(pk=aid)
    return services.connection(account)


def _request(**over):
    values = {
        "reference": "1042-S1",
        "ordered_at": datetime(2026, 12, 17, 6, 30, tzinfo=UTC),
        "deliver_to": Address(
            name="Asha Rao Kumar",
            phone="+91 98765 43210",
            line1="12 MG Road",
            line2="Near Park",
            city="Bengaluru",
            state="Karnataka",
            postal_code="560001",
            email="asha@example.com",
        ),
        "items": (
            Item("Mug", "MUG", 2, Decimal("250.00")),
            Item("Tee", "TEE-M", 1, Decimal("499")),
        ),
        "parcel": Parcel(900, 25, 20, 12),
        "cod": True,
        "value": Decimal("999.00"),
        "courier_code": "43",
    }
    values.update(over)
    return BookingRequest(**values)


def test_booking_pickup_label_tracking_cancel_and_ndr(client, tenant_a, make_plan, shiprocket):
    with tenant_context(tenant_a.tenant):
        conn = _conn(client, tenant_a, make_plan)
        shiprocket.sent.clear()

        booking = DRIVER.create_shipment(conn, _request())
        assert booking.provider_order_id == "16161616"
        assert booking.provider_shipment_id == "15151515"
        assert booking.awb == "321055706540"
        assert booking.courier_name == "Amazon Surface" and booking.courier_code == "142"
        assert booking.pickup_scheduled_for.isoformat() == "2022-11-25T14:00:00+05:30"
        order = shiprocket.sent[0]["json"]
        assert order["order_id"] == "1042-S1"
        assert order["order_date"] == "2026-12-17 12:00"  # India time
        assert order["pickup_location"] == "Casa Moderna"
        assert (order["billing_customer_name"], order["billing_last_name"]) == ("Asha", "Rao Kumar")
        assert order["billing_phone"] == "9876543210"
        assert order["billing_country"] == "India" and order["shipping_is_billing"] is True
        assert order["payment_method"] == "COD" and order["sub_total"] == "999.00"
        assert order["order_items"][0] == {
            "name": "Mug",
            "sku": "MUG",
            "units": 2,
            "selling_price": "250.00",
        }
        assert (order["weight"], order["length"], order["breadth"], order["height"]) == (
            "0.9",
            25,
            20,
            12,
        )
        assert shiprocket.sent[1]["json"] == {"shipment_id": 15151515, "courier_id": 43}

        assert DRIVER.schedule_pickup(conn, booking).isoformat() == "2021-12-10T12:39:54+05:30"
        assert shiprocket.sent[-1]["json"] == {"shipment_id": [15151515]}
        assert DRIVER.label(conn, booking).endswith("shipping-label-16104408-788830567028.pdf")
        assert shiprocket.sent[-1]["json"] == {"shipment_id": [15151515]}

        tracking = DRIVER.track(conn, booking.awb)
        assert tracking.status == base.DELIVERED and tracking.provider_status == "Delivered"
        assert [e.status for e in tracking.events] == [
            None,
            base.PENDING_PICKUP,
            base.SHIPPED,
            base.SHIPPED,
            base.IN_TRANSIT,
            base.IN_TRANSIT,
            base.OUT_FOR_DELIVERY,
            base.DELIVERED,
        ]
        last = tracking.events[-1]
        assert last.at.isoformat() == "2022-07-19T11:37:00+05:30" and last.code == "DLVD"
        assert last.location == "MADANPALLI, Madanapalli, ANDHRA PRADESH"
        assert shiprocket.sent[-1]["path"] == "courier/track/awb/321055706540"

        DRIVER.cancel(conn, booking)
        assert shiprocket.sent[-1]["json"] == {"awbs": ["321055706540"]}
        DRIVER.ndr_action(conn, booking.awb, "reattempt")
        assert shiprocket.sent[-1]["path"] == "ndr/321055706540/action"
        assert shiprocket.sent[-1]["json"] == {
            "action": "re-attempt",
            "comments": "Please deliver again.",
        }
        DRIVER.ndr_action(conn, booking.awb, "return", "Customer refused")
        assert shiprocket.sent[-1]["json"] == {"action": "return", "comments": "Customer refused"}
        with pytest.raises(base.CourierError):
            DRIVER.ndr_action(conn, booking.awb, "fake-attempt")

        # No courier could be assigned: the half-made Shiprocket order is cancelled.
        shiprocket.sent.clear()
        shiprocket.replies["courier/assign/awb"] = [(422, doc("assign_awb_422"))]
        with pytest.raises(base.CourierError) as exc:
            DRIVER.create_shipment(conn, _request(reference="1042-S2"))
        assert "The shipment id field is required." in exc.value.detail
        assert paths(shiprocket.sent) == [
            ("POST", "orders/create/adhoc"),
            ("POST", "courier/assign/awb"),
            ("POST", "orders/cancel"),
        ]
        assert shiprocket.sent[-1]["json"] == {"ids": [16161616]}


def test_webhook_payload_and_status_mapping():
    update = DRIVER.parse_webhook(doc("webhook"))
    assert update.awb == "19041424751540"
    assert update.status == base.IN_TRANSIT and update.provider_status == "IN TRANSIT"
    assert update.events[0].text == "Manifested - Manifest uploaded"
    assert update.events[0].status == base.PENDING_PICKUP
    assert update.events[1].status == base.SHIPPED  # picked up
    assert all(e.at is not None for e in update.events)
    assert update.events == sorted(update.events, key=lambda e: e.at)
    with pytest.raises(base.CourierError):
        DRIVER.parse_webhook(b'{"current_status": "IN TRANSIT"}')
    with pytest.raises(base.CourierError):
        DRIVER.parse_webhook(b"not json")

    # Every mapped status is one of ours; unknown codes (lost, damaged...) change nothing.
    assert set(STATUS.values()) <= set(base.STATUSES)
    assert STATUS[21] == base.DELIVERY_FAILED and STATUS[10] == base.RTO_DELIVERED
    for unknown in (12, 24, 25, 47, 999):
        assert unknown not in STATUS
    lost = json.loads(doc("webhook"))
    lost.update(shipment_status_id=12, shipment_status="LOST", scans=[])
    update = DRIVER.parse_webhook(json.dumps(lost).encode())
    assert update.status is None and update.provider_status == "LOST"


def test_parcel_from_products_or_the_default_box():
    box = Parcel(500, 20, 15, 10)

    def v(w=None, l=None, wd=None, h=None):  # noqa: E741
        return SimpleNamespace(weight_grams=w, length_cm=l, width_cm=wd, height_cm=h)

    assert parcel_for([], box) == box
    assert parcel_for([(v(300, 30, 20, 5), 1)], box) == Parcel(300, 30, 20, 5)
    # Several sized items stack: longest sides, summed heights.
    assert parcel_for([(v(300, 30, 20, 5), 2), (v(200, 10, 25, 4), 1)], box) == Parcel(
        800, 30, 25, 14
    )
    # A line without size uses the default box; a line without weight never goes under it.
    assert parcel_for([(v(300, 30, 20, 5), 1), (v(100), 1)], box) == Parcel(400, 20, 15, 10)
    assert parcel_for([(v(), 3)], box) == Parcel(500, 20, 15, 10)
    assert parcel_for([(v(None, 30, 20, 5), 1), (v(900, 10, 10, 10), 1)], box).weight_g == 900


def test_variants_store_a_packed_size(client, tenant_a):
    tok = owner(client)
    sized = {"weight_grams": 1200, "length_cm": 40, "width_cm": 25, "height_cm": 25}
    p = make_product(client, tok, name="Lamp", variants=[{"sku": "LAMP", "price": "900", **sized}])
    v = p["variants"][0]
    assert {k: v[k] for k in sized} == sized

    def put(**variant):
        body = product_payload(
            "Lamp", variants=[{"id": v["id"], "sku": "LAMP", "price": "900", **variant}]
        )
        return call(client, "put", f"/catalog/products/{p['id']}", tok, body)

    bad = put(**{**sized, "height_cm": 0})
    assert bad.status_code == 400 and "variants[0].height_cm" in bad.json()["fields"]
    ok = put(**{**sized, "width_cm": None})
    assert ok.status_code == 200, ok.json()
    assert ok.json()["variants"][0]["width_cm"] is None
    assert ok.json()["variants"][0]["length_cm"] == 40
