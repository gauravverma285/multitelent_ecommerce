"""Phase 13 step 5: the Delhivery driver (module ``couriers``).

Delhivery is never called: ``http.send`` is replaced by a router that answers with the response
examples from Delhivery's API reference (tests/fixtures/delhivery).
"""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import json
import urllib.parse
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.integrations import http, services
from apps.integrations.couriers import base
from apps.integrations.couriers.base import Address, Booking, BookingRequest, Item, Parcel
from apps.integrations.couriers.delhivery import DRIVER, HOSTS, NDR_CODES, STATUS, _status
from apps.integrations.models import IntegrationAccount
from core.tenant_context import tenant_context

from .test_phase5_catalog import call, owner
from .test_phase8_orders import shop  # noqa: F401
from .test_phase9_marketplace import market, onboard, seller_call  # noqa: F401
from .test_phase13_couriers import enable

pytestmark = pytest.mark.django_db
FIX = Path(__file__).parent / "fixtures" / "delhivery"
TOKEN = "dlv-test-token-73f0a9"


def doc(name: str) -> bytes:
    return (FIX / f"{name}.json").read_bytes()


def created_ok() -> bytes:
    """The reference shows no successful creation: its package example, marked successful."""
    data = json.loads(doc("create_failed_package"))
    data.update(success=True, rmk="")
    data["packages"][0].update(status="Success", remarks=[])
    return json.dumps(data).encode()


@pytest.fixture
def delhivery(monkeypatch):
    """Answers like Delhivery, from its reference's examples. ``replies`` overrides one path with
    a queue of (status, body) answers; every request is recorded in ``sent``."""
    sent: list[dict] = []
    replies: dict[str, list[tuple[int, bytes]]] = {}
    standard = {
        ("GET", "/c/api/pin-codes/json/"): (200, doc("pincodes")),
        ("GET", "/api/kinko/v1/invoice/charges/.json"): (200, doc("charges")),
        ("POST", "/api/cmu/create.json"): (200, created_ok()),
        ("POST", "/fm/request/new/"): (201, doc("pickup")),
        ("GET", "/api/p/packing_slip"): (200, doc("packing_slip_none")),
        ("GET", "/api/v1/packages/json/"): (200, doc("track")),
        ("POST", "/api/p/edit"): (200, doc("cancel")),
        ("POST", "/api/p/update"): (201, doc("ndr")),
    }

    def fake_send(method, url, *, headers, body, timeout):
        parts = urllib.parse.urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        assert host in HOSTS.values(), url
        content = headers.get("Content-Type", "")
        if body and content.startswith("application/x-www-form-urlencoded"):
            payload = dict(urllib.parse.parse_qsl(body.decode()))
        else:
            payload = json.loads(body) if body else None
        sent.append(
            {
                "method": method,
                "host": host,
                "path": parts.path,
                "query": dict(urllib.parse.parse_qsl(parts.query)),
                "headers": headers,
                "body": payload,
            }
        )
        if replies.get(parts.path):
            status, data = replies[parts.path].pop(0)
            return http.HttpResponse(status, data)
        status, data = standard[(method, parts.path)]
        return http.HttpResponse(status, data)

    monkeypatch.setattr(http, "send", fake_send)
    return SimpleNamespace(sent=sent, replies=replies)


def account_body(**over):
    return {
        "provider": "delhivery",
        "mode": "test",
        "label": "Delhivery",
        "credentials": {"api_token": TOKEN},
        "settings": {
            "pickup_location": "Casa Moderna WH",
            "pickup_postcode": "122003",
            "shipping_mode": "both",
        },
        **over,
    }


def connect(client, tok, **over):
    r = call(client, "post", "/integrations/accounts", tok, account_body(**over))
    assert r.status_code == 201, r.json()
    return r.json()


def paths(sent):
    return [(s["method"], s["path"]) for s in sent]


# ---------------------------------------------------------------------------
# Account: offered with the module, test and live hosts, token checked with a free read
# ---------------------------------------------------------------------------
def test_delhivery_is_offered_with_the_module_and_checks_the_token(
    client, tenant_a, make_plan, delhivery
):
    tok = owner(client)
    codes = {p["code"] for p in call(client, "get", "/integrations/providers", tok).json()}
    assert "delhivery" not in codes  # module off

    enable(tenant_a, make_plan)
    providers = call(client, "get", "/integrations/providers", tok).json()
    dl = next(p for p in providers if p["code"] == "delhivery")
    assert dl["kind"] == "courier" and dl["modes"] == ["test", "live"] and dl["sellers"] is True
    assert [f["name"] for f in dl["credentials"]] == ["api_token"]
    assert dl["credentials"][0]["secret"] is True
    assert [f["name"] for f in dl["settings"][:3]] == [
        "pickup_location",
        "pickup_postcode",
        "shipping_mode",
    ]

    acc = connect(client, tok)
    aid = acc["id"]
    assert TOKEN not in json.dumps(acc)
    checked = call(client, "post", f"/integrations/accounts/{aid}/test", tok).json()
    assert checked["last_check_ok"] is False  # the documented example serves 110017, not 122003

    call(
        client,
        "patch",
        f"/integrations/accounts/{aid}",
        tok,
        {"settings": {"pickup_postcode": "110017"}},
    )
    delhivery.sent.clear()
    checked = call(client, "post", f"/integrations/accounts/{aid}/test", tok).json()
    assert checked["last_check_ok"] is True, checked
    assert checked["last_check_message"] == (
        "Token accepted (test (staging)). Delhivery collects from PIN 110017 (South Delhi). "
        "The pickup location name “Casa Moderna WH” is checked by Delhivery on the first booking."
    )
    sent = delhivery.sent[0]
    assert sent["host"] == "https://staging-express.delhivery.com"  # test mode
    assert (sent["method"], sent["path"]) == ("GET", "/c/api/pin-codes/json/")
    assert sent["query"] == {"filter_codes": "110017"}
    assert sent["headers"]["Authorization"] == f"Token {TOKEN}"
    calls = call(client, "get", f"/integrations/accounts/{aid}/calls", tok).json()
    assert TOKEN not in str(calls)

    # Live mode uses production; a token Delhivery refuses gives a clear message.
    call(client, "patch", f"/integrations/accounts/{aid}", tok, {"mode": "live"})
    delhivery.replies["/c/api/pin-codes/json/"] = [(401, b'"Login or API Key Required"')]
    delhivery.sent.clear()
    wrong = call(client, "post", f"/integrations/accounts/{aid}/test", tok).json()
    assert delhivery.sent[0]["host"] == "https://track.delhivery.com"
    assert wrong["last_check_ok"] is False
    assert "rejected the API token for its live environment" in wrong["last_check_message"]

    # A PIN Delhivery does not serve, and settings that cannot work, are named.
    delhivery.replies["/c/api/pin-codes/json/"] = [(200, doc("pincodes_none"))]
    none = call(client, "post", f"/integrations/accounts/{aid}/test", tok).json()
    assert none["last_check_message"] == "Delhivery does not serve the pickup PIN code 110017."
    for settings, message in (
        ({"pickup_postcode": "12345"}, "6-digit PIN code"),
        ({"pickup_postcode": "110017", "pickup_time": "2pm"}, "HH:MM"),
    ):
        call(client, "patch", f"/integrations/accounts/{aid}", tok, {"settings": settings})
        bad = call(client, "post", f"/integrations/accounts/{aid}/test", tok).json()
        assert bad["last_check_ok"] is False and message in bad["last_check_message"]
    unknown = call(
        client,
        "patch",
        f"/integrations/accounts/{aid}",
        tok,
        {"settings": {"shipping_mode": "air"}},
    )
    assert unknown.status_code == 400 and "settings.shipping_mode" in unknown.json()["fields"]


def test_rates_for_surface_and_express(client, tenant_a, make_plan, delhivery):
    tok = owner(client)
    enable(tenant_a, make_plan)
    aid = connect(
        client, tok, settings={**account_body()["settings"], "pickup_postcode": "110017"}
    )["id"]
    assert call(client, "post", f"/integrations/accounts/{aid}/test", tok).json()["last_check_ok"]
    url = f"/integrations/accounts/{aid}/rates"
    delhivery.sent.clear()

    r = call(client, "post", url, tok, {"delivery_postcode": "110017", "weight_g": 750})
    assert r.status_code == 200, r.json()
    assert r.json() == [
        {
            "code": "S",
            "name": "Delhivery Surface",
            "charge": "47.20",  # total_amount, tax included
            "cod_charge": "0.00",
            "estimated_days": None,
            "etd": "",
        },
        {
            "code": "E",
            "name": "Delhivery Express",
            "charge": "47.20",
            "cod_charge": "0.00",
            "estimated_days": None,
            "etd": "",
        },
    ]
    assert paths(delhivery.sent) == [
        ("GET", "/c/api/pin-codes/json/"),
        ("GET", "/api/kinko/v1/invoice/charges/.json"),
        ("GET", "/api/kinko/v1/invoice/charges/.json"),
    ]
    assert delhivery.sent[1]["query"] == {
        "md": "S",
        "cgm": "750",
        "o_pin": "110017",
        "d_pin": "110017",
        "ss": "Delivered",
    }
    assert delhivery.sent[2]["query"]["md"] == "E"

    # A PIN Delhivery does not serve: no rates, no charge lookups.
    delhivery.sent.clear()
    delhivery.replies["/c/api/pin-codes/json/"] = [(200, doc("pincodes_none"))]
    r = call(client, "post", url, tok, {"delivery_postcode": "560060"})
    assert r.status_code == 200 and r.json() == []
    assert paths(delhivery.sent) == [("GET", "/c/api/pin-codes/json/")]

    # Cash on delivery needs the PIN's COD flag.
    no_cod = json.loads(doc("pincodes"))
    no_cod["delivery_codes"][0]["postal_code"]["cod"] = "N"
    delhivery.replies["/c/api/pin-codes/json/"] = [(200, json.dumps(no_cod).encode())]
    r = call(client, "post", url, tok, {"delivery_postcode": "110017", "cod": True})
    assert r.json() == []

    # Delhivery's own error text reaches staff.
    delhivery.replies["/api/kinko/v1/invoice/charges/.json"] = [
        (400, b'{"error": "Invalid destination pincode"}')
    ]
    r = call(client, "post", url, tok, {"delivery_postcode": "110017"})
    assert r.status_code == 422
    assert r.json()["detail"] == (
        "Delhivery could not price Surface delivery: Invalid destination pincode"
    )


def test_sellers_connect_their_own_delhivery_account(
    client, market, tenant_a, make_plan, delhivery
):
    enable(tenant_a, make_plan, modules=("multivendor", "couriers"), name="couriers-market")
    staff = market["staff"]
    seller = onboard(client, staff, tenant_a)["token"]
    store_acc = connect(client, staff)
    r = seller_call(client, "post", "/integrations/accounts", seller, account_body())
    assert r.status_code == 201, r.json()
    listed = seller_call(client, "get", "/integrations/accounts", seller).json()
    assert [a["id"] for a in listed] == [r.json()["id"]]
    other = seller_call(client, "post", f"/integrations/accounts/{store_acc['id']}/test", seller)
    assert other.status_code == 404


# ---------------------------------------------------------------------------
# Driver calls, against the reference's examples
# ---------------------------------------------------------------------------
def _conn(client, tenant_a, make_plan, **settings):
    tok = owner(client)
    enable(tenant_a, make_plan)
    body = account_body()
    aid = connect(client, tok, settings={**body["settings"], **settings})["id"]
    return services.connection(IntegrationAccount.objects.get(pk=aid))


def _request(**over):
    values = {
        "reference": "1042-S1",
        "ordered_at": datetime(2026, 12, 17, 6, 30, tzinfo=UTC),
        "deliver_to": Address(
            name="Asha Rao",
            phone="+91 98765 43210",
            line1="12 MG Road #4",
            line2="Near Park & Lake",
            city="Bengaluru",
            state="Karnataka",
            postal_code="560001",
        ),
        "items": (
            Item("Mug", "MUG", 2, Decimal("250.00"), hsn="6912"),
            Item("Tee", "TEE-M", 1, Decimal("499"), hsn="6109"),
        ),
        "parcel": Parcel(900, 25, 20, 12),
        "cod": True,
        "value": Decimal("999.00"),
        "courier_code": "E",
    }
    values.update(over)
    return BookingRequest(**values)


def test_booking_pickup_label_tracking_cancel_and_ndr(client, tenant_a, make_plan, delhivery):
    with tenant_context(tenant_a.tenant):
        conn = _conn(client, tenant_a, make_plan, seller_gst_tin="29ABCDE1234F1Z5")
        booking = DRIVER.create_shipment(conn, _request())
        assert booking.awb == booking.provider_shipment_id == "435510001503"
        assert booking.courier_name == "Delhivery Express" and booking.courier_code == "E"
        assert booking.provider_order_id == "YCK2_14509409182145"
        sent = delhivery.sent[-1]
        assert sent["headers"]["Content-Type"] == "application/x-www-form-urlencoded"
        assert sent["body"]["format"] == "json"
        payload = json.loads(sent["body"]["data"])
        assert payload["pickup_location"] == {"name": "Casa Moderna WH"}
        shipment = payload["shipments"][0]
        assert shipment == {
            "name": "Asha Rao",
            "add": "12 MG Road 4, Near Park and Lake",  # characters Delhivery refuses are gone
            "pin": "560001",
            "city": "Bengaluru",
            "state": "Karnataka",
            "country": "India",
            "phone": "9876543210",
            "order": "1042-S1",
            "payment_mode": "COD",
            "products_desc": "Mug x2, Tee",
            "quantity": "3",
            "total_amount": "999.00",
            "cod_amount": "999.00",
            "order_date": "2026-12-17 12:00:00",  # India time
            "weight": "900",
            "shipment_length": 25,
            "shipment_width": 20,
            "shipment_height": 12,
            "shipping_mode": "Express",
            "waybill": "",
            "hsn_code": "6109,6912",
            "seller_gst_tin": "29ABCDE1234F1Z5",
        }
        prepaid = DRIVER.create_shipment(conn, _request(cod=False, courier_code=""))
        shipment = json.loads(delhivery.sent[-1]["body"]["data"])["shipments"][0]
        assert (shipment["payment_mode"], shipment["cod_amount"]) == ("Prepaid", "0")
        assert shipment["shipping_mode"] == "Surface" and prepaid.courier_code == "S"

        # Refusals carry Delhivery's reason.
        delhivery.replies["/api/cmu/create.json"] = [
            (200, doc("create_failed_package")),
            (200, doc("create_error")),
        ]
        with pytest.raises(base.CourierError) as exc:
            DRIVER.create_shipment(conn, _request())
        assert exc.value.detail == "Delhivery did not create the shipment: Duplicate order id."
        with pytest.raises(base.CourierError) as exc:
            DRIVER.create_shipment(conn, _request())
        assert "An internal Error has occurred" in exc.value.detail

        # Pickup request for the warehouse, on the given day at the account's time.
        when = DRIVER.schedule_pickup(conn, booking, on=date(2026, 12, 18))
        assert when.isoformat() == "2018-08-29T18:30:00+05:30"  # as Delhivery confirms it
        assert delhivery.sent[-1]["body"] == {
            "pickup_location": "Casa Moderna WH",
            "pickup_date": "2026-12-18",
            "pickup_time": "14:00:00",
            "expected_package_count": 1,
        }
        delhivery.replies["/fm/request/new/"] = [(401, doc("pickup_bad_location"))]
        with pytest.raises(base.CourierError) as exc:
            DRIVER.schedule_pickup(conn, booking, on=date(2026, 12, 18))
        assert exc.value.detail == (
            "Delhivery could not request the pickup: Invalid Pickup Location ClientWarehouse "
            "matching query does not exist."
        )
        conn.account.refresh_from_db()
        assert conn.account.status != IntegrationAccount.Status.ERROR  # not a token problem

        # The reference documents no PDF label: staff are told where to print it.
        with pytest.raises(base.CourierError) as exc:
            DRIVER.label(conn, booking)
        assert "Print it in Delhivery One → Orders (waybill 435510001503)" in exc.value.detail
        assert delhivery.sent[-1]["query"] == {"wbns": "435510001503", "pdf": "true"}
        link = {"packages": [{"pdf_download_link": "https://dlv.example/label.pdf"}]}
        delhivery.replies["/api/p/packing_slip"] = [(200, json.dumps(link).encode())]
        assert DRIVER.label(conn, booking) == "https://dlv.example/label.pdf"

        # Tracking: the reference's example is a parcel returned to origin.
        tracking = DRIVER.track(conn, "72510016030")
        assert tracking.awb == "72510016030"
        assert tracking.status == base.RTO_DELIVERED and tracking.provider_status == "RTO"
        assert len(tracking.events) == 1
        scan = tracking.events[0]
        assert scan.at.isoformat() == "2013-11-11T17:13:31+05:30"
        assert scan.location == "Bengaluru_East (Karnataka)" and scan.status == base.RTO_DELIVERED
        assert delhivery.sent[-1]["query"]["waybill"] == "72510016030"
        delhivery.replies["/api/v1/packages/json/"] = [(200, doc("track_error"))]
        with pytest.raises(base.CourierError):
            DRIVER.track(conn, "")

        # Cancel, and the NDR actions.
        DRIVER.cancel(conn, booking)
        assert delhivery.sent[-1]["path"] == "/api/p/edit"
        assert delhivery.sent[-1]["body"] == {"waybill": "435510001503", "cancellation": "true"}
        delhivery.replies["/api/p/edit"] = [(200, doc("cancel_refused"))]
        with pytest.raises(base.CourierError) as exc:
            DRIVER.cancel(conn, Booking("72510017986", "72510017986", ""))
        assert "Current status is RTO RTO" in exc.value.detail

        DRIVER.ndr_action(conn, booking.awb, "reattempt")
        assert delhivery.sent[-1]["path"] == "/api/p/update"
        assert delhivery.sent[-1]["body"] == {
            "data": [{"waybill": "435510001503", "act": "RE-ATTEMPT"}]
        }
        DRIVER.ndr_action(conn, booking.awb, "return")
        assert delhivery.sent[-1]["body"] == {"waybill": "435510001503", "cancellation": "true"}
        with pytest.raises(base.CourierError):
            DRIVER.ndr_action(conn, booking.awb, "fake-attempt")


def test_pickup_day_follows_the_pickup_time(client, tenant_a, make_plan, delhivery, monkeypatch):
    from apps.integrations.couriers import delhivery as module

    with tenant_context(tenant_a.tenant):
        conn = _conn(client, tenant_a, make_plan, pickup_time="16:30")
        booking = Booking("435510001503", "435510001503", "Delhivery Surface")
        # 10:00 in India: today's 16:30 slot is still open.
        monkeypatch.setattr(
            module.timezone, "now", lambda: datetime(2026, 12, 17, 4, 30, tzinfo=UTC)
        )
        DRIVER.schedule_pickup(conn, booking)
        assert delhivery.sent[-1]["body"]["pickup_date"] == "2026-12-17"
        assert delhivery.sent[-1]["body"]["pickup_time"] == "16:30:00"
        # 15:00 in India: too late for today.
        monkeypatch.setattr(
            module.timezone, "now", lambda: datetime(2026, 12, 17, 9, 30, tzinfo=UTC)
        )
        DRIVER.schedule_pickup(conn, booking)
        assert delhivery.sent[-1]["body"]["pickup_date"] == "2026-12-18"


def test_webhook_payload_and_status_mapping():
    update = DRIVER.parse_webhook(doc("webhook"))
    assert update.awb == "XXXXXXXXXXXX"
    assert update.status == base.PENDING_PICKUP and update.provider_status == "Manifested"
    event = update.events[0]
    assert event.at.isoformat() == "2019-01-09T17:10:42.767000+05:30"
    assert event.code == "X-UCI" and event.text == "Manifest uploaded"
    assert event.location == "Chandigarh_Raiprkln_C (Chandigarh)"
    with pytest.raises(base.CourierError):
        DRIVER.parse_webhook(b'{"Shipment": {"Status": {}}}')
    with pytest.raises(base.CourierError):
        DRIVER.parse_webhook(b"not json")

    # Every mapped status is one of ours; the lifecycle tables' pairs map as documented.
    assert set(STATUS.values()) <= set(base.STATUSES)
    assert _status("UD", "Manifested") == base.PENDING_PICKUP
    assert _status("UD", "In­ Transit") == base.IN_TRANSIT  # as the docs' table writes it
    assert _status("UD", "Dispatched") == base.OUT_FOR_DELIVERY
    assert _status("DL", "Delivered") == base.DELIVERED
    assert _status("RT", "In Transit") == base.RTO_IN_TRANSIT
    assert _status("DL", "RTO") == base.RTO_DELIVERED
    # "Pending" is a failed delivery only with an NDR code; otherwise the parcel waits at the DC.
    assert _status("UD", "Pending", "EOD-74") == base.DELIVERY_FAILED
    assert _status("UD", "Pending", "X-DDD3FD") == base.IN_TRANSIT
    assert "EOD-74" in NDR_CODES and "ST-108" in NDR_CODES
    # Unknown pairs (lost, reverse pickups...) change nothing.
    assert _status("UD", "LOST") is None and _status("PP", "Scheduled") is None
    ndr = json.loads(doc("webhook"))
    ndr["Shipment"]["Status"].update(Status="Pending", StatusType="UD")
    ndr["Shipment"]["NSLCode"] = "EOD-11"
    assert DRIVER.parse_webhook(json.dumps(ndr).encode()).status == base.DELIVERY_FAILED
