"""Validation, normalisation and upgrading of page and theme content."""

from __future__ import annotations

import copy
import re
import secrets
from collections.abc import Callable
from typing import Any

from apps.builder.schema import (
    Color,
    Field,
    FieldError,
    Image,
    Select,
    clean_object,
    defaults,
)
from apps.builder.sections import RESPONSIVE_FIELDS, SECTION_TYPES, STYLE_FIELDS, SectionType

MAX_SECTIONS = 60
ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,40}$")


class ContentError(ValueError):
    """Content failed validation. ``errors`` maps a JSON path to a message."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def new_id(prefix: str = "s") -> str:
    return f"{prefix}_{secrets.token_hex(5)}"


def upgrade_section(section: dict[str, Any], stype: SectionType) -> dict[str, Any]:
    """Run per-version upgraders so old content keeps working after a type changes."""
    version = section.get("version", 1)
    if not isinstance(version, int) or version < 1 or version > stype.version:
        raise FieldError("version", f"Unsupported version {version!r} for {stype.type}.")
    settings = dict(section.get("settings") or {})
    while version < stype.version:
        upgrader: Callable[[dict[str, Any]], dict[str, Any]] | None = stype.upgraders.get(version)
        if upgrader is None:
            raise FieldError("version", f"No upgrade path from version {version} of {stype.type}.")
        settings = upgrader(settings)
        version += 1
    return {**section, "version": version, "settings": settings}


def _clean_id(value: Any, seen: set[str], path: str, prefix: str) -> str:
    if value is None or value == "":
        value = new_id(prefix)
    if not isinstance(value, str) or not ID_RE.match(value):
        raise FieldError(path, "Invalid id.")
    if value in seen:
        raise FieldError(path, "Duplicate id.")
    seen.add(value)
    return value


def clean_section(
    raw: Any, path: str, seen: set[str], *, disabled_types: frozenset[str] = frozenset()
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise FieldError(path, "Must be an object.")
    allowed_keys = {"id", "type", "version", "settings", "style", "responsive", "blocks"}
    extra = sorted(set(raw) - allowed_keys)
    if extra:
        raise FieldError(path, f"Unknown keys: {', '.join(extra)}.")
    stype = SECTION_TYPES.get(raw.get("type", ""))
    if stype is None:
        raise FieldError(f"{path}.type", "Unknown section type.")
    if stype.type in disabled_types:
        raise FieldError(f"{path}.type", "This section type is not available.")
    try:
        section = upgrade_section(raw, stype)
    except FieldError as exc:
        raise FieldError(f"{path}.{exc.path}", exc.message) from exc

    responsive = section.get("responsive") or {}
    if not isinstance(responsive, dict) or set(responsive) - {"tablet", "mobile"}:
        raise FieldError(f"{path}.responsive", "Only tablet and mobile overrides are allowed.")
    cleaned_responsive: dict[str, dict[str, Any]] = {}
    for device, overrides in responsive.items():
        if not isinstance(overrides, dict):
            raise FieldError(f"{path}.responsive.{device}", "Must be an object.")
        # Partial: only the keys the user actually overrode are kept.
        fields = tuple(f for f in RESPONSIVE_FIELDS if f.name in overrides)
        unknown = set(overrides) - {f.name for f in RESPONSIVE_FIELDS}
        if unknown:
            raise FieldError(
                f"{path}.responsive.{device}", f"Unknown settings: {', '.join(sorted(unknown))}."
            )
        cleaned_responsive[device] = clean_object(fields, overrides, f"{path}.responsive.{device}")

    blocks_raw = section.get("blocks") or []
    if blocks_raw and not stype.blocks:
        raise FieldError(f"{path}.blocks", f"{stype.label} sections cannot contain blocks.")
    if not isinstance(blocks_raw, list) or len(blocks_raw) > stype.max_blocks:
        raise FieldError(f"{path}.blocks", f"At most {stype.max_blocks} blocks.")
    block_types = {b.type: b for b in stype.blocks}
    blocks = []
    for i, b in enumerate(blocks_raw):
        bpath = f"{path}.blocks[{i}]"
        if not isinstance(b, dict) or set(b) - {"id", "type", "settings"}:
            raise FieldError(bpath, "Invalid block.")
        btype = block_types.get(b.get("type", ""))
        if btype is None:
            raise FieldError(f"{bpath}.type", "This block type is not allowed here.")
        blocks.append(
            {
                "id": _clean_id(b.get("id"), seen, f"{bpath}.id", "b"),
                "type": btype.type,
                "settings": clean_object(btype.fields, b.get("settings"), f"{bpath}.settings"),
            }
        )

    return {
        "id": _clean_id(section.get("id"), seen, f"{path}.id", "s"),
        "type": stype.type,
        "version": stype.version,
        "settings": clean_object(stype.fields, section.get("settings"), f"{path}.settings"),
        "style": clean_object(STYLE_FIELDS, section.get("style"), f"{path}.style"),
        "responsive": cleaned_responsive,
        "blocks": blocks,
    }


def clean_page_content(raw: Any, *, disabled_types: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Validate a whole page. Raises ContentError with every problem found."""
    if not isinstance(raw, dict) or set(raw) - {"sections"}:
        raise ContentError({"content": "Must be an object with a 'sections' list."})
    sections = raw.get("sections") or []
    if not isinstance(sections, list):
        raise ContentError({"sections": "Must be a list."})
    if len(sections) > MAX_SECTIONS:
        raise ContentError({"sections": f"At most {MAX_SECTIONS} sections per page."})
    seen: set[str] = set()
    errors: dict[str, str] = {}
    cleaned = []
    for i, s in enumerate(sections):
        try:
            cleaned.append(clean_section(s, f"sections[{i}]", seen, disabled_types=disabled_types))
        except FieldError as exc:
            errors[exc.path] = exc.message
    if errors:
        raise ContentError(errors)
    return {"sections": cleaned}


def new_section(type_: str) -> dict[str, Any]:
    stype = SECTION_TYPES[type_]
    return {
        "id": new_id("s"),
        "type": stype.type,
        "version": stype.version,
        "settings": defaults(stype.fields),
        "style": defaults(STYLE_FIELDS),
        "responsive": {},
        "blocks": [],
    }


def with_fresh_ids(content: dict[str, Any]) -> dict[str, Any]:
    """Copy content (e.g. from a template) with new section/block ids."""
    out = copy.deepcopy(content)
    for s in out.get("sections", []):
        s["id"] = new_id("s")
        for b in s.get("blocks", []):
            b["id"] = new_id("b")
    return out


# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------
FONTS = (
    ("system", "System"),
    ("inter", "Inter"),
    ("roboto", "Roboto"),
    ("poppins", "Poppins"),
    ("montserrat", "Montserrat"),
    ("lora", "Lora"),
    ("playfair", "Playfair Display"),
    ("nunito_sans", "Nunito Sans"),
)

THEME_FIELDS: tuple[Field, ...] = (
    Color("primary", "Primary color", default="#111827"),
    Color("secondary", "Accent color", default="#f59e0b"),
    Color("background", "Background", default="#ffffff"),
    Color("text", "Text", default="#0a0a0a"),
    Select("heading_font", "Heading font", default="inter", options=FONTS),
    Select("body_font", "Body font", default="inter", options=FONTS),
    Select(
        "radius",
        "Corner radius",
        default="md",
        options=(("none", "None"), ("sm", "Small"), ("md", "Medium"), ("lg", "Large")),
    ),
    Select(
        "button_style",
        "Buttons",
        default="solid",
        options=(("solid", "Solid"), ("outline", "Outline"), ("pill", "Pill")),
    ),
    # Template 9: "artisan" adds soft bordered cards, small caps eyebrows, circular-friendly
    # media and blank image frames, and carries the theme's fonts onto shop and account pages.
    Select(
        "look",
        "Look",
        default="classic",
        options=(("classic", "Classic"), ("artisan", "Artisan (soft, editorial)")),
    ),
    Image("logo", "Logo"),
    Image("favicon", "Favicon"),
)


def clean_theme(raw: Any) -> dict[str, Any]:
    try:
        return clean_object(THEME_FIELDS, raw, "theme")
    except FieldError as exc:
        raise ContentError({exc.path: exc.message}) from exc


def default_theme() -> dict[str, Any]:
    return defaults(THEME_FIELDS)
