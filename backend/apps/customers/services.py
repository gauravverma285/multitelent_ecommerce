"""Address book, wishlist and recently viewed (always scoped to one customer of one store)."""

from __future__ import annotations

import re
from typing import Any

from django.db import transaction

from apps.accounts.models import User
from apps.catalog.attributes import AttributeValueError, clean_text
from apps.customers.models import Address, RecentlyViewed, WishlistItem

MAX_ADDRESSES = 20
MAX_WISHLIST = 200
MAX_RECENT = 50  # kept per customer
MAX_RECENT_BATCH = 20  # views sent at once (a guest list merged on sign-in)

#: States and union territories (postal names), for Indian addresses.
INDIAN_STATES = frozenset(
    {
        "Andhra Pradesh",
        "Arunachal Pradesh",
        "Assam",
        "Bihar",
        "Chhattisgarh",
        "Goa",
        "Gujarat",
        "Haryana",
        "Himachal Pradesh",
        "Jharkhand",
        "Karnataka",
        "Kerala",
        "Madhya Pradesh",
        "Maharashtra",
        "Manipur",
        "Meghalaya",
        "Mizoram",
        "Nagaland",
        "Odisha",
        "Punjab",
        "Rajasthan",
        "Sikkim",
        "Tamil Nadu",
        "Telangana",
        "Tripura",
        "Uttar Pradesh",
        "Uttarakhand",
        "West Bengal",
        "Andaman and Nicobar Islands",
        "Chandigarh",
        "Dadra and Nagar Haveli and Daman and Diu",
        "Delhi",
        "Jammu and Kashmir",
        "Ladakh",
        "Lakshadweep",
        "Puducherry",
    }
)
PIN = re.compile(r"^[1-9][0-9]{5}$")
POSTAL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 -]{1,10}$")
INDIAN_MOBILE = re.compile(r"^[6-9][0-9]{9}$")


class CustomerDataError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def _text(
    data: dict[str, Any], key: str, errors: dict[str, str], *, max_length: int, required: bool
) -> str:
    try:
        out = clean_text(data.get(key) or "", max_length=max_length)
    except AttributeValueError as exc:
        errors[key] = exc.message
        return ""
    if required and not out:
        errors[key] = "Required."
    return out


def normalise_phone(raw: str, country: str) -> str | None:
    digits = re.sub(r"[\s().-]", "", raw or "")
    if country == "IN":
        digits = re.sub(r"^(\+91|0091|91(?=\d{10}$)|0(?=\d{10}$))", "", digits)
        return f"+91{digits}" if INDIAN_MOBILE.match(digits) else None
    if re.fullmatch(r"\+?[0-9]{6,15}", digits):
        return digits
    return None


def clean_address(data: dict[str, Any], *, partial_of: Address | None = None) -> dict[str, Any]:
    """Validate a full address (on update, missing keys keep their current values)."""
    merged = (
        {
            k: getattr(partial_of, k)
            for k in (
                "label",
                "full_name",
                "phone",
                "line1",
                "line2",
                "landmark",
                "city",
                "state",
                "postal_code",
                "country",
            )
        }
        if partial_of
        else {}
    )
    merged.update({k: v for k, v in data.items() if v is not None})
    errors: dict[str, str] = {}
    out = {
        "label": _text(merged, "label", errors, max_length=40, required=False),
        "full_name": _text(merged, "full_name", errors, max_length=120, required=True),
        "line1": _text(merged, "line1", errors, max_length=200, required=True),
        "line2": _text(merged, "line2", errors, max_length=200, required=False),
        "landmark": _text(merged, "landmark", errors, max_length=120, required=False),
        "city": _text(merged, "city", errors, max_length=100, required=True),
        "state": _text(merged, "state", errors, max_length=100, required=True),
        "postal_code": _text(merged, "postal_code", errors, max_length=12, required=True).upper(),
    }
    country = str(merged.get("country") or "IN").upper()
    if not re.fullmatch(r"[A-Z]{2}", country):
        errors["country"] = "Use a 2-letter country code."
    out["country"] = country
    if country == "IN":
        if out["postal_code"] and not PIN.match(out["postal_code"]):
            errors["postal_code"] = "Enter a 6-digit PIN code."
        if out["state"] and out["state"] not in INDIAN_STATES:
            match = next((s for s in INDIAN_STATES if s.lower() == out["state"].lower()), None)
            if match:
                out["state"] = match
            else:
                errors["state"] = "Choose an Indian state or union territory."
    elif out["postal_code"] and not POSTAL.match(out["postal_code"]):
        errors["postal_code"] = "Enter a valid postal code."
    phone = normalise_phone(str(merged.get("phone") or ""), country)
    if phone is None:
        errors["phone"] = (
            "Enter a 10-digit mobile number." if country == "IN" else "Enter a valid phone number."
        )
    out["phone"] = phone or ""
    if errors:
        raise CustomerDataError("invalid", "Please fix the highlighted fields.", 400, errors)
    return out


def _set_defaults(
    customer: User, address: Address, shipping: bool | None, billing: bool | None
) -> None:
    if shipping:
        Address.objects.filter(customer=customer, is_default_shipping=True).exclude(
            pk=address.pk
        ).update(is_default_shipping=False)
        address.is_default_shipping = True
    if billing:
        Address.objects.filter(customer=customer, is_default_billing=True).exclude(
            pk=address.pk
        ).update(is_default_billing=False)
        address.is_default_billing = True


@transaction.atomic
def create_address(customer: User, data: dict[str, Any]) -> Address:
    fields = clean_address(data)
    if Address.objects.filter(customer=customer).count() >= MAX_ADDRESSES:
        raise CustomerDataError("limit", f"You can save up to {MAX_ADDRESSES} addresses.", 409)
    first = not Address.objects.filter(customer=customer).exists()
    address = Address(customer=customer, **fields)
    _set_defaults(
        customer,
        address,
        first or bool(data.get("is_default_shipping")),
        first or bool(data.get("is_default_billing")),
    )
    address.save()
    return address


@transaction.atomic
def update_address(customer: User, address: Address, data: dict[str, Any]) -> Address:
    fields = clean_address(data, partial_of=address)
    for k, v in fields.items():
        setattr(address, k, v)
    _set_defaults(
        customer, address, data.get("is_default_shipping"), data.get("is_default_billing")
    )
    address.save()
    return address


@transaction.atomic
def delete_address(customer: User, address: Address) -> None:
    was_shipping, was_billing = address.is_default_shipping, address.is_default_billing
    address.delete()
    nxt = Address.objects.filter(customer=customer).order_by("-created_at").first()
    if nxt and (was_shipping or was_billing):
        _set_defaults(customer, nxt, was_shipping, was_billing)
        nxt.save()


@transaction.atomic
def add_to_wishlist(customer: User, product: Any) -> WishlistItem:
    existing = WishlistItem.objects.filter(customer=customer, product=product).first()
    if existing:
        return existing
    if WishlistItem.objects.filter(customer=customer).count() >= MAX_WISHLIST:
        raise CustomerDataError("limit", f"Your wishlist can hold {MAX_WISHLIST} products.", 409)
    WishlistItem.objects.bulk_create(
        [WishlistItem(customer=customer, product=product, tenant_id=customer.tenant_id)],
        ignore_conflicts=True,
    )
    return WishlistItem.objects.get(customer=customer, product=product)


def record_views(customer: User, products: list[Any]) -> None:
    """Record views, newest first; repeats move to the top. Keeps the newest MAX_RECENT."""
    from django.utils import timezone

    now = timezone.now()
    seen: set[Any] = set()
    rows = []
    for i, product in enumerate(products[:MAX_RECENT_BATCH]):
        if product.pk in seen:
            continue
        seen.add(product.pk)
        rows.append(
            RecentlyViewed(
                customer=customer,
                product=product,
                tenant_id=customer.tenant_id,
                viewed_at=now - timezone.timedelta(microseconds=i),
            )
        )
    with transaction.atomic():
        RecentlyViewed.objects.bulk_create(
            rows,
            update_conflicts=True,
            unique_fields=["customer", "product"],
            update_fields=["viewed_at"],
        )
        keep = RecentlyViewed.objects.filter(customer=customer).values("pk")[:MAX_RECENT]
        RecentlyViewed.objects.filter(customer=customer).exclude(pk__in=keep).delete()


def clear_recently_viewed(customer: User) -> None:
    RecentlyViewed.objects.filter(customer=customer).delete()
