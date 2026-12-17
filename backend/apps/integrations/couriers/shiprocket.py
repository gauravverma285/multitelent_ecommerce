"""Shiprocket driver, built to the published API (https://apidocs.shiprocket.in, read 2026-12-17).

Not yet verified with live keys: the store connects its own Shiprocket API user. Shiprocket has
no sandbox, so booking creates a real shipment on the store's wallet; signing in, listing pickup
locations, the wallet balance and rate checks are free reads.

Endpoints (base ``https://apiv2.shiprocket.in/v1/external``):

- ``POST auth/login`` (email, password of an API user) returns a token valid for 240 hours;
- ``GET settings/company/pickup`` pickup locations (nickname and PIN code);
- ``GET account/details/wallet-balance``;
- ``GET courier/serviceability/`` rates between two PIN codes;
- ``POST orders/create/adhoc`` then ``POST courier/assign/awb`` to book;
- ``POST courier/generate/pickup``, ``POST courier/generate/label``;
- ``GET courier/track/awb/{awb}``;
- ``POST orders/cancel/shipment/awbs`` (before "out for pickup"), ``POST orders/cancel``;
- ``POST ndr/{awb}/action`` (``re-attempt`` or ``return``);
- tracking webhook: JSON POST with the store's token in ``x-api-key``.
"""

from __future__ import annotations

import contextlib
import json as jsonlib
import re
import time
import urllib.parse
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from apps.integrations import http, registry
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

BASE = "https://apiv2.shiprocket.in/v1/external"
TOKEN_SECONDS = 240 * 3600  # "Auth token is valid for 240 hours"
TOKEN_RENEW_BEFORE = 24 * 3600
IST = ZoneInfo("Asia/Kolkata")

# Shiprocket shipment status ids (docs: Shipments → status codes) to ours. Others (lost, damaged,
# QC failed, international steps...) keep their text and leave our status unchanged.
STATUS: dict[int, str] = {
    1: base.PENDING_PICKUP,  # AWB assigned
    2: base.PENDING_PICKUP,  # label generated
    3: base.PENDING_PICKUP,  # pickup scheduled/generated
    4: base.PENDING_PICKUP,  # pickup queued
    5: base.PENDING_PICKUP,  # manifest generated
    13: base.PENDING_PICKUP,  # pickup error
    15: base.PENDING_PICKUP,  # pickup rescheduled
    19: base.PENDING_PICKUP,  # out for pickup
    20: base.PENDING_PICKUP,  # pickup exception
    52: base.PENDING_PICKUP,  # shipment booked
    42: base.SHIPPED,  # picked up
    6: base.SHIPPED,  # shipped
    18: base.IN_TRANSIT,
    22: base.IN_TRANSIT,  # delayed
    38: base.IN_TRANSIT,  # reached at destination hub
    39: base.IN_TRANSIT,  # misrouted
    17: base.OUT_FOR_DELIVERY,
    7: base.DELIVERED,
    21: base.DELIVERY_FAILED,  # undelivered (NDR)
    9: base.RTO_IN_TRANSIT,  # RTO initiated
    14: base.RTO_IN_TRANSIT,  # RTO acknowledged
    40: base.RTO_IN_TRANSIT,  # RTO NDR
    41: base.RTO_IN_TRANSIT,  # RTO out for delivery
    46: base.RTO_IN_TRANSIT,
    10: base.RTO_DELIVERED,
    8: base.CANCELLED,
    45: base.CANCELLED,  # cancelled before dispatch
}

NDR = {"reattempt": "re-attempt", "return": "return"}


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
def _message(res: Any, what: str) -> str:
    data = res.json()
    if res.status == 429:
        return "Shiprocket is limiting requests right now. Try again in a minute."
    if isinstance(data, dict):
        parts: list[str] = []
        errors = data.get("errors")
        if isinstance(errors, dict):
            for name, msgs in errors.items():
                text = "; ".join(str(m) for m in msgs) if isinstance(msgs, list) else str(msgs)
                parts.append(f"{name}: {text}" if name not in text.lower() else text)
        msg = str(data.get("message") or "").strip()
        if parts:
            return f"Shiprocket could not {what}: {' '.join(parts)}"[:300]
        if msg:
            return f"Shiprocket could not {what}: {msg}"[:300]
    return f"Shiprocket could not {what} (HTTP {res.status})."


def _login(conn: Connection) -> str:
    res = conn.request(
        "POST",
        f"{BASE}/auth/login",
        json={
            "email": conn.credentials.get("email", ""),
            "password": conn.credentials.get("password", ""),
        },
    )
    if res.status in (400, 401, 403, 422):
        message = (
            "Shiprocket rejected the API user's email or password. Use the API user from "
            "Shiprocket → Settings → API, not your Shiprocket login."
        )
        integrations.mark_error(conn.account, message)
        raise CourierError("auth", message, 422)
    if not res.ok:
        raise CourierError("provider", _message(res, "sign in"), 502)
    data = res.json()
    token = data.get("token") if isinstance(data, dict) else None
    if not isinstance(token, str) or not token:
        raise CourierError("bad_response", "Shiprocket did not return a sign-in token.", 502)
    conn.set_cache("token", {"token": token, "expires": int(time.time()) + TOKEN_SECONDS})
    return token


def _token(conn: Connection, *, fresh: bool = False) -> str:
    cached = conn.cache("token")
    if (
        not fresh
        and isinstance(cached, dict)
        and isinstance(cached.get("token"), str)
        and int(cached.get("expires") or 0) > time.time() + TOKEN_RENEW_BEFORE
    ):
        return str(cached["token"])
    return _login(conn)


def _api(
    conn: Connection,
    method: str,
    path: str,
    what: str,
    *,
    json: Any = None,
    query: dict[str, Any] | None = None,
    ok_empty: bool = False,
) -> Any:
    """One API call with the cached token; a 401 signs in again once and retries."""
    url = f"{BASE}/{path}"
    if query:
        url = f"{url}?{urllib.parse.urlencode(query)}"
    res = None
    for attempt in range(2):
        token = _token(conn, fresh=attempt == 1)
        res = conn.request(method, url, json=json, headers={"Authorization": f"Bearer {token}"})
        if res.status != 401:
            break
    assert res is not None
    if res.status == 401:
        message = "Shiprocket no longer accepts this API user. Check the keys and test again."
        integrations.mark_error(conn.account, message)
        raise CourierError("auth", message, 422)
    if not res.ok:
        raise CourierError("provider", _message(res, what), 422 if res.status < 500 else 502)
    data = res.json()
    if data is None and not ok_empty:
        raise CourierError("bad_response", f"Shiprocket sent an empty answer to {what}.", 502)
    return data


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------
def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0.00")


def _int(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _when(value: Any, fmt: str = "%Y-%m-%d %H:%M:%S") -> datetime | None:
    """Shiprocket times are India time without a zone ("2022-07-19 11:37:00")."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().split(".")[0]
    for f in (fmt, "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, f).replace(tzinfo=IST)
        except ValueError:
            continue
    return None


def _phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


def _kg(grams: int) -> str:
    return f"{max(grams, 1) / 1000:.3f}".rstrip("0").rstrip(".")


def _status(code: Any) -> str | None:
    number = _int(code)
    return STATUS.get(number) if number is not None else None


def _event(scan: dict[str, Any]) -> TrackingEvent:
    label = str(scan.get("sr-status-label") or "")
    return TrackingEvent(
        at=_when(scan.get("date")),
        location=str(scan.get("location") or "")[:200],
        code=str(scan.get("status") or "")[:40],
        text=str(scan.get("activity") or label)[:300],
        status=_status(scan.get("sr-status")),
    )


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------
class ShiprocketDriver(CourierDriver):
    code = "shiprocket"
    webhook_token_header = "x-api-key"  # noqa: S105  (a header name, not a secret)

    # -- account -----------------------------------------------------------
    def pickup_locations(self, conn: Connection) -> list[dict[str, Any]]:
        data = _api(conn, "GET", "settings/company/pickup", "list pickup locations")
        rows = ((data or {}).get("data") or {}).get("shipping_address") or []
        return [r for r in rows if isinstance(r, dict)]

    def pickup_postcode(self, conn: Connection) -> str:
        """PIN code of the account's pickup location (cached until the setting changes).

        A marketplace seller booking with the store's account ships from the location the store
        named for them, with the PIN code the store entered: that one is used as given."""
        name = str(conn.settings.get("pickup_location") or "").strip()
        if not name:
            raise CourierError("setup", "Set the Shiprocket pickup location first.", 422)
        given = str(conn.settings.get("pickup_postcode") or "").strip()
        if len(given) == 6 and given.isdigit():
            return given
        cached = conn.cache("pickup")
        if isinstance(cached, dict) and cached.get("name") == name and cached.get("pin"):
            return str(cached["pin"])
        rows = self.pickup_locations(conn)
        match = next(
            (r for r in rows if str(r.get("pickup_location", "")).strip().lower() == name.lower()),
            None,
        )
        if match is None:
            names = ", ".join(str(r.get("pickup_location")) for r in rows[:6]) or "none yet"
            raise CourierError(
                "setup",
                f"Shiprocket has no pickup location named “{name}”. Locations: {names}.",
                422,
            )
        pin = str(match.get("pin_code") or "").strip()
        conn.set_cache("pickup", {"name": name, "pin": pin})
        return pin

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
        data = _api(
            conn,
            "GET",
            "courier/serviceability/",
            "check couriers for this PIN code",
            query={
                "pickup_postcode": pickup_postcode,
                "delivery_postcode": delivery_postcode,
                "cod": 1 if cod else 0,
                "weight": _kg(parcel.weight_g),
                "length": parcel.length_cm,
                "breadth": parcel.width_cm,
                "height": parcel.height_cm,
                "declared_value": int(value.to_integral_value()),
            },
        )
        body = data.get("data") if isinstance(data, dict) else None
        rows = body.get("available_courier_companies") if isinstance(body, dict) else None
        rates = []
        for row in rows or []:
            if not isinstance(row, dict) or row.get("courier_company_id") in (None, ""):
                continue
            if row.get("blocked"):
                continue
            rates.append(
                CourierRate(
                    code=str(row["courier_company_id"]),
                    name=str(row.get("courier_name") or "")[:80],
                    charge=_decimal(row.get("rate", row.get("freight_charge"))),
                    cod_charge=_decimal(row.get("cod_charges")),
                    estimated_days=_int(row.get("estimated_delivery_days")),
                    etd=str(row.get("etd") or "")[:40],
                )
            )
        return sorted(rates, key=lambda r: (r.charge, r.estimated_days or 99))

    # -- booking -----------------------------------------------------------
    def create_shipment(self, conn: Connection, request: BookingRequest) -> Booking:
        to = request.deliver_to
        first, _, last = to.name.strip().partition(" ")
        sub_total = sum((i.unit_price * i.units for i in request.items), Decimal("0"))
        order = _api(
            conn,
            "POST",
            "orders/create/adhoc",
            "create the order",
            json={
                "order_id": request.reference[:50],
                "order_date": request.ordered_at.astimezone(IST).strftime("%Y-%m-%d %H:%M"),
                "pickup_location": str(conn.settings.get("pickup_location") or ""),
                "billing_customer_name": first or to.name,
                "billing_last_name": last,
                "billing_address": to.line1,
                "billing_address_2": to.line2,
                "billing_city": to.city[:30],
                "billing_pincode": to.postal_code,
                "billing_state": to.state,
                "billing_country": "India" if to.country.upper() == "IN" else to.country,
                "billing_email": to.email,
                "billing_phone": _phone(to.phone),
                "shipping_is_billing": True,
                "order_items": [
                    {
                        "name": i.name[:200],
                        "sku": i.sku,
                        "units": i.units,
                        "selling_price": str(i.unit_price),
                        **({"hsn": i.hsn} if i.hsn else {}),
                    }
                    for i in request.items
                ],
                "payment_method": "COD" if request.cod else "Prepaid",
                "sub_total": str(sub_total),
                # The parcel's value (and the cash to collect) can differ from the item prices
                # by discounts or a shipping fee; Shiprocket adds and subtracts these.
                **(
                    {"shipping_charges": str(request.value - sub_total)}
                    if request.value > sub_total
                    else {"total_discount": str(sub_total - request.value)}
                    if request.value < sub_total
                    else {}
                ),
                "length": request.parcel.length_cm,
                "breadth": request.parcel.width_cm,
                "height": request.parcel.height_cm,
                "weight": _kg(request.parcel.weight_g),
            },
        )
        order_id = str(order.get("order_id") or "") if isinstance(order, dict) else ""
        shipment_id = str(order.get("shipment_id") or "") if isinstance(order, dict) else ""
        if not shipment_id:
            msg = order.get("message") if isinstance(order, dict) else None
            raise CourierError(
                "provider", f"Shiprocket did not create the shipment: {msg or 'no shipment id'}."
            )
        try:
            assigned = _api(
                conn,
                "POST",
                "courier/assign/awb",
                "assign a courier",
                json={
                    "shipment_id": int(shipment_id),
                    **({"courier_id": int(request.courier_code)} if request.courier_code else {}),
                },
            )
            info = ((assigned or {}).get("response") or {}).get("data") or {}
            awb = str(info.get("awb_code") or "")
            if (assigned or {}).get("awb_assign_status") != 1 or not awb:
                reason = info.get("awb_assign_error") or (assigned or {}).get("message")
                raise CourierError(
                    "provider",
                    f"Shiprocket could not assign a courier: {reason or 'no AWB returned'}."[:300],
                )
        except CourierError:
            self._cancel_order(conn, order_id)
            raise
        return Booking(
            provider_shipment_id=shipment_id,
            provider_order_id=order_id,
            awb=awb,
            courier_name=str(info.get("courier_name") or "")[:80],
            courier_code=str(info.get("courier_company_id") or request.courier_code),
            pickup_scheduled_for=_when(info.get("pickup_scheduled_date")),
        )

    def _cancel_order(self, conn: Connection, order_id: str) -> None:
        """Best effort: drop a half-made booking so it does not linger in Shiprocket."""
        if not order_id:
            return
        with contextlib.suppress(CourierError, ValueError, http.ProviderUnreachable):
            _api(
                conn,
                "POST",
                "orders/cancel",
                "cancel",
                json={"ids": [int(order_id)]},
                ok_empty=True,
            )

    def schedule_pickup(
        self, conn: Connection, booking: Booking, on: date | None = None
    ) -> datetime | None:
        data = _api(
            conn,
            "POST",
            "courier/generate/pickup",
            "schedule the pickup",
            json={
                "shipment_id": [int(booking.provider_shipment_id)],
                **({"pickup_date": [on.isoformat()]} if on else {}),
            },
        )
        if not isinstance(data, dict) or data.get("pickup_status") != 1:
            msg = data.get("message") if isinstance(data, dict) else None
            raise CourierError("provider", f"Shiprocket did not schedule the pickup: {msg or '-'}.")
        return _when((data.get("response") or {}).get("pickup_scheduled_date"))

    def label(self, conn: Connection, booking: Booking) -> str:
        data = _api(
            conn,
            "POST",
            "courier/generate/label",
            "make the label",
            json={"shipment_id": [int(booking.provider_shipment_id)]},
        )
        url = data.get("label_url") if isinstance(data, dict) else None
        if not isinstance(data, dict) or data.get("label_created") != 1 or not url:
            msg = data.get("response") if isinstance(data, dict) else None
            raise CourierError("provider", f"Shiprocket did not make the label: {msg or '-'}.")
        if not str(url).startswith("https://"):
            raise CourierError(
                "bad_response", "Shiprocket returned a label link that is not HTTPS."
            )
        return str(url)

    def cancel(self, conn: Connection, booking: Booking) -> None:
        _api(
            conn,
            "POST",
            "orders/cancel/shipment/awbs",
            "cancel the shipment",
            json={"awbs": [booking.awb]},
            ok_empty=True,
        )

    def ndr_action(self, conn: Connection, awb: str, action: str, comment: str = "") -> None:
        if action not in NDR:
            raise CourierError("invalid", "Choose reattempt or return.", 400)
        _api(
            conn,
            "POST",
            f"ndr/{urllib.parse.quote(awb, safe='')}/action",
            "record the delivery decision",
            json={
                "action": NDR[action],
                "comments": comment.strip()[:200]
                or ("Please deliver again." if action == "reattempt" else "Return to origin."),
            },
            ok_empty=True,
        )

    # -- tracking ----------------------------------------------------------
    def track(self, conn: Connection, awb: str) -> Tracking:
        data = _api(conn, "GET", f"courier/track/awb/{urllib.parse.quote(awb, safe='')}", "track")
        td = (data or {}).get("tracking_data") if isinstance(data, dict) else None
        if not isinstance(td, dict):
            raise CourierError("bad_response", "Shiprocket sent no tracking data.", 502)
        tracks = td.get("shipment_track") or []
        current = tracks[0] if tracks and isinstance(tracks[0], dict) else {}
        events = [
            _event(s) for s in td.get("shipment_track_activities") or [] if isinstance(s, dict)
        ]
        events.sort(key=lambda e: e.at or datetime.min.replace(tzinfo=IST))
        text = str(current.get("current_status") or td.get("error") or "")[:120]
        return Tracking(
            awb=awb, status=_status(td.get("shipment_status")), provider_status=text, events=events
        )

    def parse_webhook(self, body: bytes) -> Tracking:
        try:
            data = jsonlib.loads(body.decode() or "null")
        except (ValueError, UnicodeDecodeError) as exc:
            raise CourierError("invalid", "Not JSON.", 400) from exc
        if not isinstance(data, dict) or not data.get("awb"):
            raise CourierError("invalid", "No AWB in the update.", 400)
        events = [_event(s) for s in data.get("scans") or [] if isinstance(s, dict)]
        events.sort(key=lambda e: e.at or datetime.min.replace(tzinfo=IST))
        return Tracking(
            awb=str(data["awb"])[:80],
            status=_status(data.get("shipment_status_id")),
            provider_status=str(data.get("shipment_status") or data.get("current_status") or "")[
                :120
            ],
            events=events,
        )


DRIVER = base.register_driver(ShiprocketDriver())


def check(conn: Connection) -> str:
    """Sign in afresh, find the pickup location, and read the wallet balance."""
    _token(conn, fresh=True)
    conn.set_cache("pickup", None)
    pin = DRIVER.pickup_postcode(conn)
    summary = (
        f"Signed in as {conn.credentials.get('email', '')}. Pickup location "
        f"“{conn.settings.get('pickup_location')}” (PIN {pin or 'not set'})."
    )
    try:
        wallet = _api(conn, "GET", "account/details/wallet-balance", "read the wallet balance")
        balance = ((wallet or {}).get("data") or {}).get("balance_amount")
        if balance not in (None, ""):
            summary += f" Wallet balance ₹{_decimal(balance)}."
    except CourierError:
        pass
    return summary


PROVIDER = registry.register(
    ProviderDef(
        code="shiprocket",
        name="Shiprocket",
        kind="courier",
        description=(
            "Book shipments with 25+ couriers through your Shiprocket account, print labels and "
            "track parcels. Rates and charges come from your Shiprocket plan and wallet."
        ),
        docs_url="https://apidocs.shiprocket.in/",
        check=check,
        credentials=(
            FieldDef(
                "email",
                "API user email",
                help="The email of the API user (Shiprocket → Settings → API), not your login.",
                max_length=254,
            ),
            FieldDef("password", "API user password", secret=True, max_length=200),
        ),
        settings=(
            FieldDef(
                "pickup_location",
                "Pickup location",
                help="The nickname of the pickup address exactly as in Shiprocket → Settings → "
                "Pickup Addresses.",
                max_length=100,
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
        modes=("live",),
        sellers=True,
        module="couriers",
        setup_notes=(
            "In Shiprocket open Settings → API → Configure → Create an API User. Use an email "
            "address that is not already a Shiprocket login, then enter that email and password "
            "here.",
            "Add your warehouse in Shiprocket under Settings → Pickup Addresses and type its "
            "nickname below.",
            "Shiprocket has no test mode. Testing the connection and checking rates are free; "
            "booking a shipment creates a real shipment and is charged to your Shiprocket wallet.",
        ),
    )
)
