"""Pure GST arithmetic for tax-inclusive prices (no database access).

The amount the customer pays never changes. This module only works out how much of each amount
is taxable value and how much is tax, and how that tax splits:
- intra-state supply: CGST + SGST;
- inter-state supply: IGST.

Rounding rules (an accountant must confirm them before a store goes live with GST):
- taxable value = net * 100 / (100 + rate), rounded half-up to the paisa;
- tax = net - taxable value, so the two always add back to exactly what was charged;
- CGST = tax / 2 rounded half-up, and SGST = tax - CGST, so the halves always add up.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

PAISA = Decimal("0.01")
ZERO = Decimal("0.00")

#: Rates a product or category may carry, in percent. The list covers the slabs from before and
#: after the 2025 reform; each store picks the ones that apply to its goods.
ALLOWED_RATES = tuple(Decimal(r) for r in ("0", "0.25", "3", "5", "12", "18", "28", "40"))

#: GST state codes by the state / union territory names used in addresses
#: (apps.customers.services.INDIAN_STATES).
STATE_CODES: dict[str, str] = {
    "Jammu and Kashmir": "01",
    "Himachal Pradesh": "02",
    "Punjab": "03",
    "Chandigarh": "04",
    "Uttarakhand": "05",
    "Haryana": "06",
    "Delhi": "07",
    "Rajasthan": "08",
    "Uttar Pradesh": "09",
    "Bihar": "10",
    "Sikkim": "11",
    "Arunachal Pradesh": "12",
    "Nagaland": "13",
    "Manipur": "14",
    "Mizoram": "15",
    "Tripura": "16",
    "Meghalaya": "17",
    "Assam": "18",
    "West Bengal": "19",
    "Jharkhand": "20",
    "Odisha": "21",
    "Chhattisgarh": "22",
    "Madhya Pradesh": "23",
    "Gujarat": "24",
    "Dadra and Nagar Haveli and Daman and Diu": "26",
    "Maharashtra": "27",
    "Karnataka": "29",
    "Goa": "30",
    "Lakshadweep": "31",
    "Kerala": "32",
    "Tamil Nadu": "33",
    "Puducherry": "34",
    "Andaman and Nicobar Islands": "35",
    "Telangana": "36",
    "Andhra Pradesh": "37",
    "Ladakh": "38",
}
STATE_NAMES: dict[str, str] = {code: name for name, code in STATE_CODES.items()}
#: Place-of-supply code for supplies outside India.
OTHER_COUNTRY = "96"

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
HSN_RE = re.compile(r"^[0-9]{4}([0-9]{2}){0,2}$")  # 4, 6 or 8 digits (SAC codes are 6)
_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_checksum(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        v = _CHARS.index(ch) * (2 if i % 2 else 1)
        total += v // 36 + v % 36
    return _CHARS[(36 - total % 36) % 36]


def gstin_problem(gstin: str) -> str:
    """Return why a GSTIN is invalid, or "" when it is valid."""
    if not GSTIN_RE.match(gstin):
        return "Enter the 15-character GSTIN, for example 27AAPFU0939F1ZV."
    if gstin[:2] not in STATE_NAMES:
        return "The first two digits are not a valid state code."
    if gstin_checksum(gstin[:14]) != gstin[14]:
        return "This GSTIN's check character is wrong. Check for a typing mistake."
    return ""


def place_of_supply(address: dict | None) -> str:
    """The state code of a delivery / billing address, "96" abroad, "" if unknown."""
    if not address:
        return ""
    if str(address.get("country") or "IN").upper() != "IN":
        return OTHER_COUNTRY
    return STATE_CODES.get(str(address.get("state") or ""), "")


def money(value: Decimal) -> Decimal:
    return value.quantize(PAISA, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Split:
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal

    @property
    def tax(self) -> Decimal:
        return self.cgst + self.sgst + self.igst


def split(net: Decimal, rate: Decimal, *, intra_state: bool) -> Split:
    """Split a tax-inclusive amount into taxable value and tax."""
    net = money(net)
    if net <= 0 or rate <= 0:
        return Split(max(net, ZERO), ZERO, ZERO, ZERO)
    taxable = money(net * 100 / (100 + rate))
    tax = net - taxable
    if intra_state:
        cgst = money(tax / 2)
        return Split(taxable, cgst, tax - cgst, ZERO)
    return Split(taxable, ZERO, ZERO, tax)


def financial_year(day: date) -> str:
    """Indian financial year (April to March) label, e.g. 2026-27."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


_ONES = [
    "Zero",
    "One",
    "Two",
    "Three",
    "Four",
    "Five",
    "Six",
    "Seven",
    "Eight",
    "Nine",
    "Ten",
    "Eleven",
    "Twelve",
    "Thirteen",
    "Fourteen",
    "Fifteen",
    "Sixteen",
    "Seventeen",
    "Eighteen",
    "Nineteen",
]
_TENS = ["_", "_", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_thousand(n: int) -> str:
    parts = []
    if n >= 100:
        parts.append(f"{_ONES[n // 100]} Hundred")
        n %= 100
    if n >= 20:
        parts.append(_TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else ""))
    elif n:
        parts.append(_ONES[n])
    return " ".join(parts)


def _indian_words(n: int) -> str:
    if n == 0:
        return "Zero"
    parts = []
    for size, name in ((10_000_000, "Crore"), (100_000, "Lakh"), (1000, "Thousand")):
        if n >= size:
            parts.append(f"{_indian_words(n // size)} {name}")
            n %= size
    if n:
        parts.append(_below_thousand(n))
    return " ".join(parts)


def amount_in_words(amount: Decimal) -> str:
    """Rupees in words for the invoice, Indian numbering (lakh / crore)."""
    amount = money(amount)
    rupees = int(amount)
    paise = int((amount - rupees) * 100)
    out = f"Rupees {_indian_words(rupees)}"
    if paise:
        out += f" and {_indian_words(paise)} Paise"
    return out + " Only"
