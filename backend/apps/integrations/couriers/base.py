"""The courier interface every driver implements, and the values it passes around.

Drivers turn one provider's API into these calls. They never touch our orders or shipments: the
fulfilment code (Phase 13 step 6) decides what to book and what a tracking update changes. Each
call gets the account's ``Connection`` (decrypted keys, settings, cache) and raises
``CourierError`` with a message staff can act on.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import ClassVar

from apps.integrations.services import Connection, IntegrationError

# Our shipment statuses that a courier update may set. Provider codes outside a driver's table
# map to None: the provider's text is kept and our status stays as it is.
PENDING_PICKUP = "pending_pickup"
SHIPPED = "shipped"
IN_TRANSIT = "in_transit"
OUT_FOR_DELIVERY = "out_for_delivery"
DELIVERED = "delivered"
DELIVERY_FAILED = "delivery_failed"  # NDR: an attempt failed, the courier asks what to do
RTO_IN_TRANSIT = "rto_in_transit"
RTO_DELIVERED = "rto_delivered"
CANCELLED = "cancelled"
STATUSES = (
    PENDING_PICKUP,
    SHIPPED,
    IN_TRANSIT,
    OUT_FOR_DELIVERY,
    DELIVERED,
    DELIVERY_FAILED,
    RTO_IN_TRANSIT,
    RTO_DELIVERED,
    CANCELLED,
)

NDR_ACTIONS = ("reattempt", "return")


class CourierError(IntegrationError):
    """The provider refused or failed. ``detail`` is shown to staff as is."""

    def __init__(self, code: str, detail: str, status: int = 422) -> None:
        super().__init__(code, detail, status)


@dataclass(frozen=True, slots=True)
class Parcel:
    weight_g: int
    length_cm: int
    width_cm: int
    height_cm: int


DEFAULT_PARCEL = Parcel(weight_g=500, length_cm=20, width_cm=15, height_cm=10)


@dataclass(frozen=True, slots=True)
class Address:
    name: str
    phone: str
    line1: str
    city: str
    state: str
    postal_code: str
    country: str = "IN"
    line2: str = ""
    email: str = ""


@dataclass(frozen=True, slots=True)
class Item:
    name: str
    sku: str
    units: int
    unit_price: Decimal
    hsn: str = ""


@dataclass(frozen=True, slots=True)
class BookingRequest:
    #: Our unique reference for this booking (the provider rejects repeats, even cancelled ones).
    reference: str
    ordered_at: datetime
    deliver_to: Address
    items: tuple[Item, ...]
    parcel: Parcel
    cod: bool
    #: Order value of the parcel, and the amount to collect when ``cod``.
    value: Decimal
    #: The courier chosen from ``serviceability`` (its ``code``); empty lets the provider choose.
    courier_code: str = ""


@dataclass(frozen=True, slots=True)
class CourierRate:
    code: str
    name: str
    charge: Decimal
    cod_charge: Decimal
    estimated_days: int | None
    #: The provider's own delivery estimate, as text (e.g. "Jul 01, 2024").
    etd: str = ""


@dataclass(frozen=True, slots=True)
class Booking:
    provider_shipment_id: str
    awb: str
    courier_name: str
    courier_code: str = ""
    provider_order_id: str = ""
    pickup_scheduled_for: datetime | None = None


@dataclass(frozen=True, slots=True)
class TrackingEvent:
    at: datetime | None
    location: str
    code: str
    text: str
    #: Our status for this event, or None when the provider's code is not one we map.
    status: str | None


@dataclass(slots=True)
class Tracking:
    awb: str
    #: Our status now, or None when unknown (keep the current one).
    status: str | None
    provider_status: str
    events: list[TrackingEvent] = field(default_factory=list)


class CourierDriver:
    """One courier provider. Subclasses set ``code`` and implement every method."""

    code: ClassVar[str]
    #: Header carrying the shared token on the provider's tracking webhook.
    webhook_token_header: ClassVar[str] = ""

    def pickup_postcode(self, conn: Connection) -> str:
        raise NotImplementedError

    def parcel_defaults(self, conn: Connection) -> Parcel:
        """The account's default box (settings ``default_weight_g`` and ``default_*_cm``)."""

        def num(key: str, fallback: int) -> int:
            try:
                value = int(conn.settings.get(key) or 0)
            except (TypeError, ValueError):
                value = 0
            return value if 0 < value <= 100_000 else fallback

        return Parcel(
            weight_g=num("default_weight_g", DEFAULT_PARCEL.weight_g),
            length_cm=min(num("default_length_cm", DEFAULT_PARCEL.length_cm), 1000),
            width_cm=min(num("default_width_cm", DEFAULT_PARCEL.width_cm), 1000),
            height_cm=min(num("default_height_cm", DEFAULT_PARCEL.height_cm), 1000),
        )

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
        raise NotImplementedError

    def create_shipment(self, conn: Connection, request: BookingRequest) -> Booking:
        raise NotImplementedError

    def schedule_pickup(
        self, conn: Connection, booking: Booking, on: date | None = None
    ) -> datetime | None:
        raise NotImplementedError

    def label(self, conn: Connection, booking: Booking) -> str:
        """URL of the printable label (PDF)."""
        raise NotImplementedError

    def track(self, conn: Connection, awb: str) -> Tracking:
        raise NotImplementedError

    def cancel(self, conn: Connection, booking: Booking) -> None:
        raise NotImplementedError

    def ndr_action(self, conn: Connection, awb: str, action: str, comment: str = "") -> None:
        raise NotImplementedError

    def parse_webhook(self, body: bytes) -> Tracking:
        """One tracking update pushed by the provider (the token is checked by the caller)."""
        raise NotImplementedError


_DRIVERS: dict[str, CourierDriver] = {}


def register_driver(driver: CourierDriver) -> CourierDriver:
    _DRIVERS[driver.code] = driver
    return driver


def unregister_driver(code: str) -> None:
    """Tests only."""
    _DRIVERS.pop(code, None)


def get_driver(code: str) -> CourierDriver | None:
    return _DRIVERS.get(code)


def driver_codes() -> tuple[str, ...]:
    return tuple(_DRIVERS)
