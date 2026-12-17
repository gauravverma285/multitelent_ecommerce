"""Courier work that does not depend on one provider: the parcel for some order lines, and a
rate check for a connected account."""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from apps.integrations import http
from apps.integrations import services as integrations
from apps.integrations.couriers.base import (
    CourierDriver,
    CourierError,
    CourierRate,
    Parcel,
    get_driver,
)
from apps.integrations.models import IntegrationAccount

PIN = re.compile(r"^[1-9][0-9]{5}$")


class _Sized(Protocol):
    weight_grams: int | None
    length_cm: int | None
    width_cm: int | None
    height_cm: int | None


def driver_for(account: IntegrationAccount) -> CourierDriver:
    driver = get_driver(account.provider)
    if driver is None:
        raise CourierError("not_courier", "This integration is not a courier account.", 400)
    return driver


def parcel_for(lines: Iterable[tuple[_Sized, int]], default: Parcel) -> Parcel:
    """The parcel for some variants and quantities.

    Weight: the products' weights when every line has one, otherwise the larger of the known
    weight and the account's default. Size: one item with a packed size ships in its own box;
    several items that all have sizes are stacked (longest length and width, summed heights);
    anything else uses the account's default box.
    """
    items = [(v, q) for v, q in lines if q > 0]
    if not items:
        return default
    known = sum((v.weight_grams or 0) * q for v, q in items)
    every_weight = all(v.weight_grams for v, _ in items)
    weight = known if every_weight else max(known, default.weight_g)
    sized = all(v.length_cm and v.width_cm and v.height_cm for v, _ in items)
    if not sized:
        return Parcel(weight, default.length_cm, default.width_cm, default.height_cm)
    return Parcel(
        weight_g=max(weight, 1),
        length_cm=max(int(v.length_cm or 0) for v, _ in items),
        width_cm=max(int(v.width_cm or 0) for v, _ in items),
        height_cm=min(sum(int(v.height_cm or 0) * q for v, q in items), 1000),
    )


def usable(account: IntegrationAccount) -> None:
    if account.status == IntegrationAccount.Status.DISABLED:
        raise CourierError("disabled", "This courier account is disabled.", 409)
    if not account.last_check_ok:
        raise CourierError(
            "not_tested", "Test the connection successfully before using this account.", 409
        )


def _int(value: Any, name: str, low: int, high: int, errors: dict[str, str]) -> int | None:
    if value in (None, ""):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = None
    if number is None or isinstance(value, bool) or not low <= number <= high:
        errors[name] = f"Enter a whole number from {low} to {high}."
        return None
    return number


def parcel_from(data: dict[str, Any], default: Parcel, errors: dict[str, str]) -> Parcel:
    """``default`` with the weight and sizes staff typed (empty keeps the default)."""
    weight = _int(data.get("weight_g"), "weight_g", 1, 100_000, errors)
    sizes = {
        k: _int(data.get(k), k, 1, 1000, errors) for k in ("length_cm", "width_cm", "height_cm")
    }
    return Parcel(
        weight_g=weight or default.weight_g,
        length_cm=sizes["length_cm"] or default.length_cm,
        width_cm=sizes["width_cm"] or default.width_cm,
        height_cm=sizes["height_cm"] or default.height_cm,
    )


def check_rates(account: IntegrationAccount, data: dict[str, Any]) -> list[CourierRate]:
    """Rates from the account's pickup location to a PIN code, for a parcel staff describe."""
    driver = driver_for(account)
    usable(account)
    errors: dict[str, str] = {}
    pin = str(data.get("delivery_postcode") or "").strip()
    if not PIN.match(pin):
        errors["delivery_postcode"] = "Enter a 6-digit PIN code."
    conn = integrations.connection(account)
    parcel = parcel_from(data, driver.parcel_defaults(conn), errors)
    try:
        value = Decimal(str(data.get("value") or "0")).quantize(Decimal("0.01"))
        if value < 0 or value > Decimal("10000000"):
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        errors["value"] = "Enter the parcel value in rupees."
        value = Decimal("0")
    if errors:
        raise integrations.IntegrationError("invalid", "Check the highlighted fields.", 400, errors)
    try:
        return driver.serviceability(
            conn,
            pickup_postcode=driver.pickup_postcode(conn),
            delivery_postcode=pin,
            parcel=parcel,
            cod=data.get("cod") is True,
            value=value,
        )
    except http.ProviderUnreachable as exc:
        raise CourierError("unreachable", str(exc), 502) from exc
