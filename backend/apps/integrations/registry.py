"""Provider definitions. Each driver registers one; the admin and seller forms are built from it.

A definition lists the credential fields (secret or not), the non-secret settings, the modes the
provider offers, whether sellers may connect their own account, the module that must be on, and a
``check`` that makes one harmless read call to prove the keys work.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from apps.integrations.services import Connection

Kind = Literal["courier", "messaging", "payouts"]
FieldKind = Literal["text", "choice", "number", "boolean"]


@dataclass(frozen=True, slots=True)
class FieldDef:
    name: str
    label: str
    secret: bool = False
    required: bool = True
    help: str = ""
    kind: FieldKind = "text"
    choices: tuple[tuple[str, str], ...] = ()
    max_length: int = 500


@dataclass(frozen=True, slots=True)
class ProviderDef:
    code: str
    name: str
    kind: Kind
    description: str
    docs_url: str
    #: Returns a short summary ("Signed in as ..."); raises IntegrationError when the keys fail.
    check: Callable[[Connection], str]
    credentials: tuple[FieldDef, ...] = ()
    settings: tuple[FieldDef, ...] = ()
    modes: tuple[str, ...] = ("live",)
    sellers: bool = False
    #: Module that must be enabled for the provider to be offered (None: always).
    module: str | None = None
    #: Shown under the form: where to find each key, what to paste into the provider's panel.
    setup_notes: tuple[str, ...] = field(default=())


_PROVIDERS: dict[str, ProviderDef] = {}


def register(defn: ProviderDef) -> ProviderDef:
    if defn.code in _PROVIDERS and _PROVIDERS[defn.code] is not defn:
        raise ValueError(f"Integration provider {defn.code!r} is already registered.")
    _PROVIDERS[defn.code] = defn
    return defn


def unregister(code: str) -> None:
    """Tests only."""
    _PROVIDERS.pop(code, None)


def get(code: str) -> ProviderDef | None:
    return _PROVIDERS.get(code)


def all_providers() -> list[ProviderDef]:
    return sorted(_PROVIDERS.values(), key=lambda p: (p.kind, p.name))
