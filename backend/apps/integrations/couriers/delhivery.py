"""Delhivery driver, built to the published API (https://delhivery-express-api-doc.readme.io, read
2026-12-17).

Not yet verified with live keys: the store connects its own Delhivery account with the API token
Delhivery gives it. Delhivery has a staging environment (``test`` mode, with a test token from its
onboarding team) and production (``live``). The token never expires; it goes in every request as
``Authorization: Token <token>``.

Endpoints (live ``https://track.delhivery.com``, test ``https://staging-express.delhivery.com``):

- ``GET /c/api/pin-codes/json/?filter_codes=`` serviceability of one PIN code;
- ``GET /api/kinko/v1/invoice/charges/.json`` shipping charge (``md`` E or S, ``cgm`` grams,
  ``o_pin``, ``d_pin``, ``ss=Delivered``);
- ``POST /api/cmu/create.json`` (form ``format=json&data=<json>``) creates the shipment; Delhivery
  assigns the waybill;
- ``POST /fm/request/new/`` pickup request for the warehouse;
- ``GET /api/p/packing_slip?wbns=`` packing slip (documented as JSON only);
- ``GET /api/v1/packages/json/?waybill=`` tracking;
- ``POST /api/p/edit`` with ``"cancellation": "true"`` cancels;
- ``POST /api/p/update`` NDR actions (``RE-ATTEMPT``);
- push webhook: Delhivery's team points scans at our URL with the headers we give them.
"""

from __future__ import annotations

import json as jsonlib
import re
import urllib.parse
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from django.utils import timezone

from apps.integrations import registry
from apps.integrations import services as integrations
from apps.integrations.couriers import base
from apps.integrations.couriers.base import (
    Booking,
    BookingRequest,
    CourierDriver,
    CourierError,
    CourierRate,
    Parcel,
    Tracking,
    TrackingEvent,
)
from apps.integrations.registry import FieldDef, ProviderDef
from apps.integrations.services import Connection

HOSTS = {
    "test": "https://staging-express.delhivery.com",
    "live": "https://track.delhivery.com",
}
IST = ZoneInfo("Asia/Kolkata")
PIN = re.compile(r"^[1-9][0-9]{5}$")
HHMM = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])$")
DEFAULT_PICKUP_TIME = "14:00"

# Delhivery's two services: our courier ``code`` is the charges API's ``md`` value.
MODES = {"S": ("Surface", "Delhivery Surface"), "E": ("Express", "Delhivery Express")}
MODE_SETTING = {"surface": ("S",), "express": ("E",), "both": ("S", "E")}

# NSL status codes on a "Pending" package after a failed delivery attempt (the NDR API's list of
# codes that allow a re-attempt or a deferred delivery).
NDR_CODES = frozenset(
    {
        "EOD-3",
        "EOD-6",
        "EOD-11",
        "EOD-15",
        "EOD-16",
        "EOD-43",
        "EOD-69",
        "EOD-74",
        "EOD-86",
        "EOD-104",
        "ST-108",
    }
)

# (StatusType, Status) to ours, from the reference's package lifecycle tables. "Pending" on a
# forward parcel is only a failed delivery when its code is an NDR code (see ``_status``).
STATUS: dict[tuple[str, str], str] = {
    ("UD", "manifested"): base.PENDING_PICKUP,
    ("UD", "not picked"): base.PENDING_PICKUP,
    ("UD", "open"): base.PENDING_PICKUP,
    ("UD", "scheduled"): base.PENDING_PICKUP,
    ("UD", "in transit"): base.IN_TRANSIT,
    ("UD", "pending"): base.IN_TRANSIT,
    ("UD", "dispatched"): base.OUT_FOR_DELIVERY,
    ("DL", "delivered"): base.DELIVERED,
    ("RT", "in transit"): base.RTO_IN_TRANSIT,
    ("RT", "pending"): base.RTO_IN_TRANSIT,
    ("RT", "dispatched"): base.RTO_IN_TRANSIT,
    ("DL", "rto"): base.RTO_DELIVERED,
    ("RTO", "rto"): base.RTO_DELIVERED,  # the tracking example's older spelling
    ("CN", "cancelled"): base.CANCELLED,
    ("UD", "cancelled"): base.CANCELLED,
}

# Characters the order API refuses in plain payloads (reference: order creation, point 8).
_BAD_CHARS = str.maketrans({"&": " and ", "#": " ", "%": " ", ";": ",", "\\": " "})


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
def _host(conn: Connection) -> str:
    return HOSTS["test" if conn.mode == "test" else "live"]


def _message(res: Any, what: str) -> str:
    if res.status == 429:
        return "Delhivery is limiting requests right now. Try again in a few minutes."
    data = res.json()
    text = ""
    if isinstance(data, dict):
        for key in ("error", "detail", "rmk", "remark", "message", "pickup_location"):
            if data.get(key):
                text = str(data[key])
                break
    elif isinstance(data, str):
        text = data
    elif data is None and res.body:
        text = res.text(200)
    text = " ".join(text.split())
    if text:
        return f"Delhivery could not {what}: {text}"[:300]
    return f"Delhivery could not {what} (HTTP {res.status})."


def _api(
    conn: Connection,
    method: str,
    path: str,
    what: str,
    *,
    json: Any = None,
    form: dict[str, Any] | None = None,
    query: dict[str, Any] | None = None,
) -> Any:
    url = f"{_host(conn)}{path}"
    if query:
        url = f"{url}?{urllib.parse.urlencode(query)}"
    token = str(conn.credentials.get("api_token") or "").strip()
    res = conn.request(
        method, url, json=json, form=form, headers={"Authorization": f"Token {token}"}
    )
    data = res.json()
    if res.status in (401, 403) and not (isinstance(data, dict) and "pickup_location" in data):
        env = "test (staging)" if conn.mode == "test" else "live"
        message = (
            f"Delhivery rejected the API token for its {env} environment. Copy the token from "
            "Delhivery One → Settings → API Setup, and use the test token only in test mode."
        )
        integrations.mark_error(conn.account, message)
        raise CourierError("auth", message, 422)
    if not res.ok:
        raise CourierError("provider", _message(res, what), 422 if res.status < 500 else 502)
    if data is None:
        raise CourierError("bad_response", f"Delhivery sent no readable answer to {what}.", 502)
    return data


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------
def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0.00")


def _when(value: Any) -> datetime | None:
    """Delhivery times are India time without a zone ("2019-01-09T17:10:42.767")."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=IST)


def _clean(text: str, limit: int = 250) -> str:
    return " ".join(str(text or "").translate(_BAD_CHARS).split())[:limit]


def _phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


def _status(status_type: Any, status: Any, code: Any = "") -> str | None:
    kind = str(status_type or "").strip().upper()
    name = " ".join(str(status or "").replace("­", "").split()).lower()
    if kind == "UD" and name == "pending" and str(code or "").strip().upper() in NDR_CODES:
        return base.DELIVERY_FAILED
    return STATUS.get((kind, name))


def _remarks(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(str(v) for v in value if v)
    return str(value or "")


def _modes(conn: Connection) -> tuple[str, ...]:
    return MODE_SETTING.get(str(conn.settings.get("shipping_mode") or "surface"), ("S",))


def _pickup_name(conn: Connection) -> str:
    name = str(conn.settings.get("pickup_location") or "").strip()
    if not name:
        raise CourierError("setup", "Set the Delhivery pickup location name first.", 422)
    return name


def _pickup_slot(conn: Connection, on: date | None) -> tuple[date, str]:
    """The pickup date and time: the given day, else today when the slot is still 2 hours away,
    else tomorrow, at the account's pickup time (14:00 when not set)."""
    raw = str(conn.settings.get("pickup_time") or DEFAULT_PICKUP_TIME).strip()
    match = HHMM.match(raw)
    if not match:
        raise CourierError("setup", "Set the pickup time as HH:MM, e.g. 14:00.", 422)
    hour, minute = int(match.group(1)), int(match.group(2))
    if on is None:
        now = timezone.now().astimezone(IST)
        slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        on = now.date() if slot - now >= timedelta(hours=2) else now.date() + timedelta(days=1)
    return on, f"{hour:02d}:{minute:02d}:00"


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------
class DelhiveryDriver(CourierDriver):
    code = "delhivery"
    webhook_token_header = "x-api-key"  # noqa: S105  (a header name, not a secret)

    # -- account -----------------------------------------------------------
    def pickup_postcode(self, conn: Connection) -> str:
        pin = str(conn.settings.get("pickup_postcode") or "").strip()
        if not PIN.match(pin):
            raise CourierError(
                "setup", "Set the 6-digit PIN code of your Delhivery pickup location.", 422
            )
        return pin

    def pin_details(self, conn: Connection, pin: str) -> dict[str, Any] | None:
        """Delhivery's serviceability row for one PIN code, or None when it does not serve it."""
        data = _api(
            conn,
            "GET",
            "/c/api/pin-codes/json/",
            "check this PIN code",
            query={"filter_codes": pin},
        )
        rows = data.get("delivery_codes") if isinstance(data, dict) else None
        for row in rows or []:
            info = row.get("postal_code") if isinstance(row, dict) else None
            if isinstance(info, dict) and str(info.get("pin")) == pin:
                return info
        return None

    # -- rates -------------------------------------------------------------
    def serviceability(
        self,
        conn: Connection,
        *,
        pickup_postcode: str,
        delivery_postcode: str,
        parcel: Parcel,
        cod: bool,
        value: Decimal,
    ) -> list[CourierRate]:
        info = self.pin_details(conn, delivery_postcode)
        if info is None or info.get("pre_paid" if not cod else "cod") != "Y":
            return []
        rates = []
        for md in _modes(conn):
            data = _api(
                conn,
                "GET",
                "/api/kinko/v1/invoice/charges/.json",
                f"price {MODES[md][0]} delivery",
                query={
                    "md": md,
                    "cgm": max(parcel.weight_g, 1),
                    "o_pin": pickup_postcode,
                    "d_pin": delivery_postcode,
                    "ss": "Delivered",
                },
            )
            row = data[0] if isinstance(data, list) and data else data
            if not isinstance(row, dict) or row.get("total_amount") in (None, ""):
                raise CourierError("bad_response", "Delhivery sent no shipping charge.", 502)
            rates.append(
                CourierRate(
                    code=md,
                    name=MODES[md][1],
                    charge=_decimal(row.get("total_amount")),
                    cod_charge=_decimal(row.get("charge_COD")),
                    estimated_days=None,
                    etd="Remote area" if info.get("is_oda") == "Y" else "",
                )
            )
        return sorted(rates, key=lambda r: r.charge)

    # -- booking -----------------------------------------------------------
    def create_shipment(self, conn: Connection, request: BookingRequest) -> Booking:
        to = request.deliver_to
        md = request.courier_code if request.courier_code in MODES else _modes(conn)[0]
        hsn = ",".join(sorted({i.hsn for i in request.items if i.hsn}))
        desc = ", ".join(f"{i.name} x{i.units}" if i.units > 1 else i.name for i in request.items)
        shipment: dict[str, Any] = {
            "name": _clean(to.name, 100),
            "add": _clean(", ".join(p for p in (to.line1, to.line2) if p)),
            "pin": to.postal_code,
            "city": _clean(to.city, 60),
            "state": _clean(to.state, 60),
            "country": "India" if to.country.upper() == "IN" else to.country,
            "phone": _phone(to.phone),
            "order": _clean(request.reference, 50),
            "payment_mode": "COD" if request.cod else "Prepaid",
            "products_desc": _clean(desc),
            "quantity": str(sum(i.units for i in request.items)),
            "total_amount": str(request.value),
            "cod_amount": str(request.value if request.cod else Decimal("0")),
            "order_date": request.ordered_at.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"),
            "weight": str(max(request.parcel.weight_g, 1)),
            "shipment_length": request.parcel.length_cm,
            "shipment_width": request.parcel.width_cm,
            "shipment_height": request.parcel.height_cm,
            "shipping_mode": MODES[md][0],
            "waybill": "",
        }
        if hsn:
            shipment["hsn_code"] = hsn
        gstin = str(conn.settings.get("seller_gst_tin") or "").strip()
        if gstin:
            shipment["seller_gst_tin"] = gstin
        payload = {"pickup_location": {"name": _pickup_name(conn)}, "shipments": [shipment]}
        data = _api(
            conn,
            "POST",
            "/api/cmu/create.json",
            "create the shipment",
            form={"format": "json", "data": jsonlib.dumps(payload)},
        )
        packages = data.get("packages") if isinstance(data, dict) else None
        package = packages[0] if isinstance(packages, list) and packages else {}
        waybill = str(package.get("waybill") or "") if isinstance(package, dict) else ""
        if str(package.get("status") or "").lower() != "success" or not waybill:
            reason = _remarks(package.get("remarks")) or (data or {}).get("rmk") or "no waybill"
            raise CourierError(
                "provider", f"Delhivery did not create the shipment: {reason}."[:300]
            )
        return Booking(
            provider_shipment_id=waybill,
            awb=waybill,
            courier_name=MODES[md][1],
            courier_code=md,
            provider_order_id=str(package.get("refnum") or request.reference),
        )

    def schedule_pickup(
        self, conn: Connection, booking: Booking, on: date | None = None
    ) -> datetime | None:
        day, at = _pickup_slot(conn, on)
        data = _api(
            conn,
            "POST",
            "/fm/request/new/",
            "request the pickup",
            json={
                "pickup_location": _pickup_name(conn),
                "pickup_date": day.isoformat(),
                "pickup_time": at,
                "expected_package_count": 1,
            },
        )
        if not isinstance(data, dict) or not data.get("pickup_id"):
            raise CourierError("provider", "Delhivery did not confirm the pickup request.")
        when = f"{data.get('pickup_date') or day.isoformat()}T{data.get('pickup_time') or at}"
        return _when(when)

    def label(self, conn: Connection, booking: Booking) -> str:
        # The reference documents the packing slip as JSON for the client to lay out. Ask for a
        # PDF anyway and use its link when one comes back; otherwise say where to print it.
        data = _api(
            conn,
            "GET",
            "/api/p/packing_slip",
            "find the label",
            query={"wbns": booking.awb, "pdf": "true"},
        )
        packages = data.get("packages") if isinstance(data, dict) else None
        package = packages[0] if isinstance(packages, list) and packages else {}
        url = package.get("pdf_download_link") if isinstance(package, dict) else None
        if isinstance(url, str) and url.startswith("https://"):
            return url
        raise CourierError(
            "no_label",
            "Delhivery's API returned no printable label. Print it in Delhivery One → Orders "
            f"(waybill {booking.awb}).",
            422,
        )

    def cancel(self, conn: Connection, booking: Booking) -> None:
        data = _api(
            conn,
            "POST",
            "/api/p/edit",
            "cancel the shipment",
            json={"waybill": booking.awb, "cancellation": "true"},
        )
        if not isinstance(data, dict) or data.get("status") is not True:
            reason = (data or {}).get("error") or (data or {}).get("remark") or "-"
            raise CourierError("provider", f"Delhivery did not cancel the shipment: {reason}.")

    def ndr_action(self, conn: Connection, awb: str, action: str, comment: str = "") -> None:
        if action == "reattempt":
            _api(
                conn,
                "POST",
                "/api/p/update",
                "ask for another delivery attempt",
                json={"data": [{"waybill": awb, "act": "RE-ATTEMPT"}]},
            )
            return
        if action == "return":
            # The NDR API has no return action; cancelling a forward parcel returns it to origin.
            self.cancel(conn, Booking(provider_shipment_id=awb, awb=awb, courier_name=""))
            return
        raise CourierError("invalid", "Choose reattempt or return.", 400)

    # -- tracking ----------------------------------------------------------
    def track(self, conn: Connection, awb: str) -> Tracking:
        data = _api(
            conn,
            "GET",
            "/api/v1/packages/json/",
            "track",
            query={"waybill": awb, "token": str(conn.credentials.get("api_token") or "")},
        )
        if isinstance(data, dict) and data.get("Error"):
            raise CourierError("provider", f"Delhivery could not track: {data['Error']}"[:300])
        rows = data.get("ShipmentData") if isinstance(data, dict) else None
        shipment = rows[0].get("Shipment") if rows and isinstance(rows[0], dict) else None
        if not isinstance(shipment, dict):
            raise CourierError("bad_response", "Delhivery sent no tracking data.", 502)
        events = []
        for scan in shipment.get("Scans") or []:
            detail = scan.get("ScanDetail") if isinstance(scan, dict) else None
            if isinstance(detail, dict):
                events.append(
                    TrackingEvent(
                        at=_when(detail.get("StatusDateTime") or detail.get("ScanDateTime")),
                        location=str(detail.get("ScannedLocation") or "")[:200],
                        code=str(detail.get("StatusCode") or detail.get("ScanType") or "")[:40],
                        text=str(detail.get("Instructions") or detail.get("Scan") or "")[:300],
                        status=_status(
                            detail.get("ScanType"), detail.get("Scan"), detail.get("StatusCode")
                        ),
                    )
                )
        events.sort(key=lambda e: e.at or datetime.min.replace(tzinfo=IST))
        current = shipment.get("Status") if isinstance(shipment.get("Status"), dict) else {}
        return Tracking(
            awb=str(shipment.get("AWB") or awb)[:80],
            status=_status(
                current.get("StatusType"), current.get("Status"), current.get("StatusCode")
            ),
            provider_status=str(current.get("Status") or "")[:120],
            events=events,
        )

    def parse_webhook(self, body: bytes) -> Tracking:
        try:
            data = jsonlib.loads(body.decode() or "null")
        except (ValueError, UnicodeDecodeError) as exc:
            raise CourierError("invalid", "Not JSON.", 400) from exc
        shipment = data.get("Shipment") if isinstance(data, dict) else None
        if not isinstance(shipment, dict) or not shipment.get("AWB"):
            raise CourierError("invalid", "No AWB in the update.", 400)
        current = shipment.get("Status") if isinstance(shipment.get("Status"), dict) else {}
        status = _status(current.get("StatusType"), current.get("Status"), shipment.get("NSLCode"))
        event = TrackingEvent(
            at=_when(current.get("StatusDateTime")),
            location=str(current.get("StatusLocation") or "")[:200],
            code=str(shipment.get("NSLCode") or current.get("StatusType") or "")[:40],
            text=str(current.get("Instructions") or current.get("Status") or "")[:300],
            status=status,
        )
        return Tracking(
            awb=str(shipment["AWB"])[:80],
            status=status,
            provider_status=str(current.get("Status") or "")[:120],
            events=[event],
        )


DRIVER = base.register_driver(DelhiveryDriver())


def check(conn: Connection) -> str:
    """Prove the token with a free read: Delhivery's serviceability of the pickup PIN code."""
    _pickup_name(conn)
    pin = DRIVER.pickup_postcode(conn)
    _pickup_slot(conn, date.today())
    info = DRIVER.pin_details(conn, pin)
    env = "test (staging)" if conn.mode == "test" else "live"
    if info is None:
        raise CourierError("setup", f"Delhivery does not serve the pickup PIN code {pin}.", 422)
    if info.get("pickup") != "Y":
        raise CourierError("setup", f"Delhivery does not collect parcels from PIN code {pin}.", 422)
    return (
        f"Token accepted ({env}). Delhivery collects from PIN {pin} "
        f"({info.get('district') or 'district not given'}). The pickup location name "
        f"“{conn.settings.get('pickup_location')}” is checked by Delhivery on the first booking."
    )


PROVIDER = registry.register(
    ProviderDef(
        code="delhivery",
        name="Delhivery",
        kind="courier",
        description=(
            "Ship with Delhivery on your own Delhivery account: Surface and Express rates, "
            "booking, pickup requests and tracking. Charges follow your Delhivery contract."
        ),
        docs_url="https://delhivery-express-api-doc.readme.io/",
        check=check,
        credentials=(
            FieldDef(
                "api_token",
                "API token",
                secret=True,
                help="Delhivery One → Settings → API Setup. Test mode needs the test token "
                "from Delhivery's onboarding team.",
                max_length=200,
            ),
        ),
        settings=(
            FieldDef(
                "pickup_location",
                "Pickup location name",
                help="The warehouse name exactly as registered with Delhivery (it is "
                "case-sensitive).",
                max_length=100,
            ),
            FieldDef(
                "pickup_postcode",
                "Pickup PIN code",
                help="The PIN code of that warehouse, used for rates.",
                max_length=6,
            ),
            FieldDef(
                "shipping_mode",
                "Service",
                kind="choice",
                required=False,
                choices=(
                    ("surface", "Surface"),
                    ("express", "Express"),
                    ("both", "Surface and Express"),
                ),
                help="The Delhivery services on your contract. Surface when empty.",
            ),
            FieldDef(
                "pickup_time",
                "Pickup time",
                required=False,
                help="Time for pickup requests, as HH:MM in India time. 14:00 when empty.",
                max_length=5,
            ),
            FieldDef(
                "seller_gst_tin",
                "GSTIN",
                required=False,
                help="Sent with each shipment. Leave empty if Delhivery already has it.",
                max_length=15,
            ),
            FieldDef(
                "default_weight_g",
                "Default parcel weight (g)",
                kind="number",
                required=False,
                help="Used when a product has no weight. 500 g when empty.",
            ),
            FieldDef(
                "default_length_cm",
                "Default box length (cm)",
                kind="number",
                required=False,
                help="Used when a product has no packed size. 20 x 15 x 10 cm when empty.",
            ),
            FieldDef("default_width_cm", "Default box width (cm)", kind="number", required=False),
            FieldDef("default_height_cm", "Default box height (cm)", kind="number", required=False),
        ),
        modes=("test", "live"),
        sellers=True,
        module="couriers",
        setup_notes=(
            "Copy the API token from Delhivery One → Settings → API Setup. Generating a new "
            "token there stops the old one at once.",
            "Register your warehouse with Delhivery (Delhivery One → Settings → Pickup "
            "Locations) and type its name and PIN code below.",
            "Test mode uses Delhivery's staging environment and its test token. In live mode, "
            "testing the connection and checking rates are free; Delhivery bills a shipment "
            "once it is picked up.",
            "Delhivery's tracking push (webhook) is set up by their team on request.",
        ),
    )
)
