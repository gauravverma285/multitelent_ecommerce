"""Typed registry of platform settings.

Only keys declared here can be stored. Values are validated by type before
saving; reads fall back to the declared default.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email


def _bool(value: Any) -> bool:
    if not isinstance(value, bool):
        raise ValidationError("Must be true or false.")
    return value


def _int_range(lo: int, hi: int) -> Callable[[Any], int]:
    def check(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            raise ValidationError(f"Must be a whole number between {lo} and {hi}.")
        return value

    return check


def _text(max_length: int) -> Callable[[Any], str]:
    def check(value: Any) -> str:
        if not isinstance(value, str) or len(value) > max_length:
            raise ValidationError(f"Must be text of at most {max_length} characters.")
        return value.strip()

    return check


def _email(value: Any) -> str:
    if not isinstance(value, str):
        raise ValidationError("Must be an email address.")
    if value:
        validate_email(value)
    return value.strip().lower()


@dataclass(frozen=True, slots=True)
class SettingDef:
    key: str
    label: str
    description: str
    kind: str  # "boolean" | "integer" | "text" | "email"
    default: Callable[[], Any]
    validate: Callable[[Any], Any]


SETTINGS: dict[str, SettingDef] = {
    d.key: d
    for d in (
        SettingDef(
            "platform.name",
            "Platform name",
            "Shown in emails and the console.",
            "text",
            lambda: "Commerce Platform",
            _text(100),
        ),
        SettingDef(
            "support.email",
            "Support email",
            "Where tenants can reach platform support.",
            "email",
            lambda: "",
            _email,
        ),
        SettingDef(
            "tenants.default_trial_days",
            "Default trial days",
            "Trial length for new tenants when their plan defines none.",
            "integer",
            lambda: 14,
            _int_range(0, 365),
        ),
        SettingDef(
            "security.platform_mfa_required",
            "Require MFA for platform staff",
            "Platform staff must enrol an authenticator app before they can sign in.",
            "boolean",
            lambda: settings.PLATFORM_MFA_REQUIRED_DEFAULT,
            _bool,
        ),
    )
}
