"""Access-token (JWT) issuing and verification.

RS256 with a ``kid`` header so keys can be rotated: the active key signs,
``JWT_VERIFICATION_KEYS`` lists older public keys still accepted.
Permissions are intentionally NOT embedded in the token.
"""

from __future__ import annotations

import functools
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from apps.accounts.models import AuthSession, User
from core.ids import uuid7


class InvalidToken(Exception):
    pass


@dataclass(frozen=True, slots=True)
class AccessClaims:
    sub: uuid.UUID
    tid: uuid.UUID | None
    aud: str
    ptype: str
    sid: uuid.UUID
    ver: int
    jti: str
    exp: int


@functools.cache
def _signing_key() -> Any:
    pem = settings.JWT_SIGNING_KEY
    if not pem:
        path = Path(settings.JWT_SIGNING_KEY_PATH)
        if not path.exists():
            raise ImproperlyConfigured(
                f"JWT signing key not found at {path}. Run `manage.py generate_jwt_keys`."
            )
        pem = path.read_text()
    return serialization.load_pem_private_key(pem.encode(), password=None)


@functools.cache
def _verification_keys() -> dict[str, Any]:
    keys: dict[str, Any] = {settings.JWT_SIGNING_KEY_ID: _signing_key().public_key()}
    for kid, path in (settings.JWT_VERIFICATION_KEYS or {}).items():
        keys[kid] = serialization.load_pem_public_key(Path(path).read_bytes())
    return keys


def issue_access_token(user: User, session: AuthSession) -> tuple[str, int]:
    now = datetime.now(UTC)
    ttl = int(settings.ACCESS_TOKEN_TTL.total_seconds())
    payload = {
        "iss": settings.JWT_ISSUER,
        "aud": session.audience,
        "sub": str(user.pk),
        "tid": str(user.tenant_id) if user.tenant_id else None,
        "ptype": user.principal_type,
        "sid": str(session.pk),
        "ver": user.token_version,
        "jti": str(uuid7()),
        "iat": int(now.timestamp()),
        "exp": int(now.timestamp()) + ttl,
        "typ": "access",
    }
    token = jwt.encode(
        payload,
        _signing_key(),
        algorithm=settings.JWT_ALGORITHM,
        headers={"kid": settings.JWT_SIGNING_KEY_ID},
    )
    return token, ttl


def decode_access_token(token: str, *, audience: str) -> AccessClaims:
    try:
        header = jwt.get_unverified_header(token)
        key = _verification_keys().get(header.get("kid", ""))
        if key is None:
            raise InvalidToken("unknown_key")
        data = jwt.decode(
            token,
            key,
            algorithms=[settings.JWT_ALGORITHM],
            audience=audience,
            issuer=settings.JWT_ISSUER,
            options={"require": ["exp", "iat", "sub", "aud", "iss", "sid", "jti"]},
            leeway=10,
        )
        if data.get("typ") != "access":
            raise InvalidToken("wrong_type")
        return AccessClaims(
            sub=uuid.UUID(data["sub"]),
            tid=uuid.UUID(data["tid"]) if data.get("tid") else None,
            aud=data["aud"],
            ptype=data["ptype"],
            sid=uuid.UUID(data["sid"]),
            ver=int(data["ver"]),
            jti=data["jti"],
            exp=int(data["exp"]),
        )
    except jwt.ExpiredSignatureError as exc:
        raise InvalidToken("token_expired") from exc
    except (jwt.InvalidTokenError, ValueError, KeyError, TypeError) as exc:
        raise InvalidToken("token_invalid") from exc
