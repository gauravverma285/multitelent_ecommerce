"""Typed, strictly validated fields for page-builder content.

Every value stored in a page or theme passes through these validators. There is
no HTML field type: text is plain text and is escaped by the renderer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

HEX_COLOR = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
YOUTUBE_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
VIMEO_ID = re.compile(r"^\d{6,12}$")
SAFE_PATH = re.compile(r"^/[A-Za-z0-9\-._~/%?=&#+]*$")


class FieldError(ValueError):
    def __init__(self, path: str, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message


@dataclass(frozen=True, slots=True)
class Field:
    """Base field. ``kind`` is what the builder UI renders."""

    name: str
    label: str
    kind: str = "text"
    default: Any = None
    help: str = ""

    def clean(self, value: Any, path: str) -> Any:  # pragma: no cover - overridden
        raise NotImplementedError

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "kind": self.kind,
            "default": self.default,
            "help": self.help,
        }


@dataclass(frozen=True, slots=True)
class Text(Field):
    max_length: int = 200
    multiline: bool = False
    required: bool = False
    kind: str = "text"
    default: Any = ""

    def clean(self, value: Any, path: str) -> str:
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise FieldError(path, "Must be text.")
        value = value.replace("\r\n", "\n")
        if not self.multiline:
            value = value.replace("\n", " ")
        value = value.strip()
        if len(value) > self.max_length:
            raise FieldError(path, f"At most {self.max_length} characters.")
        if self.required and not value:
            raise FieldError(path, "This field is required.")
        # Control characters (other than newlines) are never meaningful in content.
        if any(ord(c) < 32 and c not in "\n\t" for c in value):
            raise FieldError(path, "Contains invalid characters.")
        return value

    def describe(self) -> dict[str, Any]:
        return {
            **Field.describe(self),
            "kind": "textarea" if self.multiline else "text",
            "max_length": self.max_length,
        }


def clean_url(value: Any, path: str, *, allow_empty: bool = True) -> str:
    if value in (None, ""):
        if allow_empty:
            return ""
        raise FieldError(path, "This field is required.")
    if not isinstance(value, str) or len(value) > 2000:
        raise FieldError(path, "Enter a valid link.")
    value = value.strip()
    if value.startswith("/") and not value.startswith("//"):
        if not SAFE_PATH.match(value):
            raise FieldError(path, "Enter a valid link.")
        return value
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        # Blocks javascript:, data:, vbscript:, protocol-relative URLs, etc.
        raise FieldError(path, "Links must start with / or https://.")
    return value


@dataclass(frozen=True, slots=True)
class Url(Field):
    kind: str = "url"
    default: Any = ""

    def clean(self, value: Any, path: str) -> str:
        return clean_url(value, path)


@dataclass(frozen=True, slots=True)
class Image(Field):
    """URL of an uploaded media asset (or an absolute https image URL)."""

    kind: str = "image"
    default: Any = ""

    def clean(self, value: Any, path: str) -> str:
        url = clean_url(value, path)
        if url.startswith("http://"):
            raise FieldError(path, "Images must use https.")
        return url


@dataclass(frozen=True, slots=True)
class Color(Field):
    kind: str = "color"
    default: Any = ""

    def clean(self, value: Any, path: str) -> str:
        if value in (None, ""):
            return ""
        if not isinstance(value, str) or not HEX_COLOR.match(value):
            raise FieldError(path, "Use a hex color such as #1a2b3c.")
        return value.lower()


@dataclass(frozen=True, slots=True)
class Number(Field):
    minimum: int = 0
    maximum: int = 100
    kind: str = "number"
    default: Any = 0

    def clean(self, value: Any, path: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise FieldError(path, "Must be a number.")
        if not self.minimum <= value <= self.maximum:
            raise FieldError(path, f"Must be between {self.minimum} and {self.maximum}.")
        return int(value)

    def describe(self) -> dict[str, Any]:
        return {**Field.describe(self), "minimum": self.minimum, "maximum": self.maximum}


@dataclass(frozen=True, slots=True)
class Select(Field):
    options: tuple[tuple[str, str], ...] = ()
    kind: str = "select"

    def clean(self, value: Any, path: str) -> str:
        allowed = {v for v, _ in self.options}
        if value not in allowed:
            raise FieldError(path, f"Choose one of: {', '.join(sorted(allowed))}.")
        return value

    def describe(self) -> dict[str, Any]:
        return {
            **Field.describe(self),
            "options": [{"value": v, "label": lab} for v, lab in self.options],
        }


@dataclass(frozen=True, slots=True)
class MultiSelect(Field):
    options: tuple[tuple[str, str], ...] = ()
    kind: str = "multiselect"
    default: Any = field(default_factory=list)

    def clean(self, value: Any, path: str) -> list[str]:
        if value is None:
            return []
        allowed = {v for v, _ in self.options}
        if not isinstance(value, list) or any(v not in allowed for v in value):
            raise FieldError(path, f"Choose from: {', '.join(sorted(allowed))}.")
        return sorted(set(value))

    def describe(self) -> dict[str, Any]:
        return {
            **Field.describe(self),
            "options": [{"value": v, "label": lab} for v, lab in self.options],
        }


@dataclass(frozen=True, slots=True)
class Boolean(Field):
    kind: str = "boolean"
    default: Any = False

    def clean(self, value: Any, path: str) -> bool:
        if not isinstance(value, bool):
            raise FieldError(path, "Must be true or false.")
        return value


@dataclass(frozen=True, slots=True)
class Video(Field):
    """YouTube / Vimeo link or https MP4. Stored normalised as provider + id/url."""

    kind: str = "video"
    default: Any = ""

    def clean(self, value: Any, path: str) -> str:
        if value in (None, ""):
            return ""
        # Accept the stored (normalised) form too, so re-validating saved content is idempotent.
        if isinstance(value, str):
            provider, _, rest = value.partition(":")
            if provider == "youtube" and YOUTUBE_ID.match(rest):
                return value
            if provider == "vimeo" and VIMEO_ID.match(rest):
                return value
            if provider == "mp4":
                url = clean_url(rest, path)
                if urlparse(url).scheme == "https" and urlparse(url).path.lower().endswith(".mp4"):
                    return f"mp4:{url}"
                raise FieldError(path, "Use a YouTube or Vimeo link, or an https .mp4 file.")
        url = clean_url(value, path)
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if host in (
            "youtube.com",
            "www.youtube.com",
            "m.youtube.com",
            "youtu.be",
            "www.youtube-nocookie.com",
        ):
            vid = (
                parsed.path.lstrip("/")
                if host == "youtu.be"
                else (parse_qs(parsed.query).get("v") or [""])[0]
            )
            if not vid and parsed.path.startswith(("/embed/", "/shorts/")):
                vid = parsed.path.split("/")[2]
            if not YOUTUBE_ID.match(vid or ""):
                raise FieldError(path, "Not a valid YouTube link.")
            return f"youtube:{vid}"
        if host in ("vimeo.com", "www.vimeo.com", "player.vimeo.com"):
            vid = parsed.path.rstrip("/").split("/")[-1]
            if not VIMEO_ID.match(vid):
                raise FieldError(path, "Not a valid Vimeo link.")
            return f"vimeo:{vid}"
        if parsed.scheme == "https" and parsed.path.lower().endswith(".mp4"):
            return f"mp4:{url}"
        raise FieldError(path, "Use a YouTube or Vimeo link, or an https .mp4 file.")


@dataclass(frozen=True, slots=True)
class ListOf(Field):
    """Repeatable group of sub-fields (slides, testimonials, links...)."""

    fields: tuple[Field, ...] = ()
    max_items: int = 12
    kind: str = "list"
    default: Any = field(default_factory=list)

    def clean(self, value: Any, path: str) -> list[dict[str, Any]]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise FieldError(path, "Must be a list.")
        if len(value) > self.max_items:
            raise FieldError(path, f"At most {self.max_items} items.")
        return [clean_object(self.fields, item, f"{path}[{i}]") for i, item in enumerate(value)]

    def describe(self) -> dict[str, Any]:
        return {
            **Field.describe(self),
            "max_items": self.max_items,
            "fields": [f.describe() for f in self.fields],
        }


def clean_object(fields: tuple[Field, ...], data: Any, path: str) -> dict[str, Any]:
    """Validate a settings object: unknown keys rejected, missing keys defaulted."""
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise FieldError(path, "Must be an object.")
    known = {f.name for f in fields}
    unknown = sorted(set(data) - known)
    if unknown:
        raise FieldError(path, f"Unknown settings: {', '.join(unknown)}.")
    out: dict[str, Any] = {}
    for f in fields:
        raw = data.get(f.name, default_of(f))
        out[f.name] = f.clean(raw, f"{path}.{f.name}")
    return out


def default_of(f: Field) -> Any:
    if isinstance(f, ListOf | MultiSelect):
        return list(f.default) if f.default else []
    return f.default


def defaults(fields: tuple[Field, ...]) -> dict[str, Any]:
    return {f.name: default_of(f) for f in fields}
