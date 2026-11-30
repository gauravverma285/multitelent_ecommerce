"""Typed validation of dynamic attribute values.

Values are stored in ``Product.attributes`` as JSON keyed by attribute code. Every value is
validated against its definition here; nothing unvalidated reaches the database, and the
stored form is canonical (cleaning a cleaned value returns it unchanged).
"""

from __future__ import annotations

import math
import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

HEX = re.compile(r"^#[0-9a-f]{6}$")
MAX_TEXT = 500
MAX_MULTI = 50
MAX_NUMBER = Decimal("1e12")


class AttributeValueError(ValueError):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True, slots=True)
class AttributeSpec:
    """Plain description of an attribute, decoupled from the ORM (used by tests and services)."""

    code: str
    name: str
    type: str
    is_required: bool = False
    options: tuple[str, ...] = ()
    units: tuple[str, ...] = ()
    default_value: Any = None
    labels: dict[str, str] = field(default_factory=dict)


def clean_text(value: Any, *, max_length: int = MAX_TEXT, multiline: bool = False) -> str:
    if not isinstance(value, str):
        raise AttributeValueError("Must be text.")
    value = unicodedata.normalize("NFC", value).replace("\r\n", "\n").strip()
    for ch in value:
        if ch in "\t\n":
            continue  # whitespace: kept as line breaks (multiline) or collapsed below
        if unicodedata.category(ch) in ("Cc", "Cf", "Co", "Cs"):
            raise AttributeValueError("Contains characters that are not allowed.")
    if multiline:
        value = "\n".join(" ".join(line.split()) for line in value.split("\n"))
    else:
        value = " ".join(value.split())
    if len(value) > max_length:
        raise AttributeValueError(f"At most {max_length} characters.")
    return value


def clean_number(value: Any) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise AttributeValueError("Must be a number.")
    try:
        d = Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise AttributeValueError("Must be a number.") from exc
    if not d.is_finite() or abs(d) >= MAX_NUMBER:
        raise AttributeValueError("Number out of range.")
    d = d.quantize(Decimal("0.000001")).normalize()
    as_int = int(d)
    if d == as_int:
        return as_int
    f = float(d)
    if math.isinf(f) or math.isnan(f):
        raise AttributeValueError("Number out of range.")
    return f


def _clean_option(value: Any, spec: AttributeSpec) -> str:
    if not isinstance(value, str) or value not in spec.options:
        raise AttributeValueError("Choose one of the available options.")
    return value


def clean_value(
    spec: AttributeSpec,
    value: Any,
    *,
    known_assets: set[str] | None = None,
    known_documents: set[str] | None = None,
) -> Any:
    """Return the canonical stored form of ``value`` or raise ``AttributeValueError``."""
    t = spec.type
    if t == "text":
        return clean_text(value)
    if t == "number":
        return clean_number(value)
    if t == "dropdown":
        return _clean_option(value, spec)
    if t == "multi_select":
        if not isinstance(value, list):
            raise AttributeValueError("Must be a list of options.")
        if len(value) > MAX_MULTI:
            raise AttributeValueError(f"At most {MAX_MULTI} options.")
        out: list[str] = []
        for v in value:
            v = _clean_option(v, spec)
            if v not in out:
                out.append(v)
        # Keep the attribute's option order, so equal sets have one stored form.
        return sorted(out, key=spec.options.index)
    if t == "boolean":
        if not isinstance(value, bool):
            raise AttributeValueError("Must be yes or no.")
        return value
    if t == "date":
        if not isinstance(value, str):
            raise AttributeValueError("Use a date like 2026-01-31.")
        try:
            return date.fromisoformat(value.strip()).isoformat()
        except ValueError as exc:
            raise AttributeValueError("Use a date like 2026-01-31.") from exc
    if t in ("image", "file"):
        known = known_assets if t == "image" else known_documents
        try:
            ident = str(uuid.UUID(str(value)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise AttributeValueError("Choose an uploaded file.") from exc
        if known is not None and ident not in known:
            raise AttributeValueError("Choose an uploaded file.")
        return ident
    if t == "color":
        if not isinstance(value, str) or not HEX.match(value.strip().lower()):
            raise AttributeValueError("Use a hex color like #1a2b3c.")
        return value.strip().lower()
    if t == "measurement":
        if not isinstance(value, dict) or set(value) != {"value", "unit"}:
            raise AttributeValueError("Give a value and a unit.")
        if value["unit"] not in spec.units:
            raise AttributeValueError("Choose one of the allowed units.")
        return {"value": clean_number(value["value"]), "unit": value["unit"]}
    if t == "range":
        if not isinstance(value, dict) or set(value) != {"min", "max"}:
            raise AttributeValueError("Give a minimum and a maximum.")
        lo, hi = clean_number(value["min"]), clean_number(value["max"])
        if lo > hi:
            raise AttributeValueError("The minimum must not be above the maximum.")
        return {"min": lo, "max": hi}
    raise AttributeValueError("Unknown attribute type.")


def is_empty(value: Any) -> bool:
    return value is None or value == "" or value == []


def clean_values(
    specs: dict[str, AttributeSpec],
    values: Any,
    *,
    known_assets: set[str] | None = None,
    known_documents: set[str] | None = None,
    enforce_required: bool = True,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate a whole ``{code: value}`` mapping against the applicable attribute specs.

    Returns ``(cleaned, errors)``. Unknown codes are errors, empty values are dropped, defaults
    fill missing values, and required attributes must end up with a value.
    """
    errors: dict[str, str] = {}
    cleaned: dict[str, Any] = {}
    if not isinstance(values, dict):
        return {}, {"attributes": "Must be an object of attribute values."}
    for code, raw in values.items():
        spec = specs.get(code)
        if spec is None:
            errors[f"attributes.{code}"] = (
                "This attribute does not apply to the product's categories."
            )
            continue
        if is_empty(raw):
            continue
        try:
            cleaned[code] = clean_value(
                spec, raw, known_assets=known_assets, known_documents=known_documents
            )
        except AttributeValueError as exc:
            errors[f"attributes.{code}"] = exc.message
    for code, spec in specs.items():
        if code in cleaned or f"attributes.{code}" in errors:
            continue
        if not is_empty(spec.default_value):
            try:
                cleaned[code] = clean_value(
                    spec,
                    spec.default_value,
                    known_assets=known_assets,
                    known_documents=known_documents,
                )
                continue
            except AttributeValueError:
                pass  # a stale default (e.g. removed option) is ignored, never stored
        if spec.is_required and enforce_required:
            errors[f"attributes.{code}"] = "Required."
    return cleaned, errors


def display_value(spec: AttributeSpec, value: Any) -> str:
    """Human-readable form used for specifications and search."""
    if spec.type == "dropdown":
        return spec.labels.get(value, value)
    if spec.type == "multi_select":
        return ", ".join(spec.labels.get(v, v) for v in value)
    if spec.type == "boolean":
        return "Yes" if value else "No"
    if spec.type == "measurement":
        return f"{value['value']} {value['unit']}"
    if spec.type == "range":
        return f"{value['min']}-{value['max']}"
    return str(value)
