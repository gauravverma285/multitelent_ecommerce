"""TOTP multi-factor authentication.

Flow (platform realm):
1. Password accepted -> if the user has MFA: ``{"mfa_required": true, "mfa_token": ...}``;
   if MFA is mandatory but not enrolled: ``{"mfa_enrollment_required": true, ...}``.
   No access/refresh tokens are issued at this point.
2. ``mfa/verify`` (code or recovery code) or ``mfa/enroll/confirm`` completes sign-in.

The ``mfa_token`` is a 5-minute signed JWT (typ ``mfa``) bound to user, realm and purpose,
and single-use. TOTP secrets are Fernet-encrypted at rest; a code is accepted at most once
(replay protection per time step).
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import jwt
import pyotp
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from apps.accounts.models import MfaRecoveryCode, User
from apps.accounts.realms import RealmSpec
from apps.accounts.tokens import _signing_key, _verification_keys
from core.cache import platform_key
from core.ids import uuid7

RECOVERY_CODE_COUNT = 10


class MfaError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


# ---------------------------------------------------------------------------
# Secret encryption
# ---------------------------------------------------------------------------
def _fernet() -> Fernet:
    key = settings.MFA_ENCRYPTION_KEY
    if not key:
        digest = hashlib.sha256(f"mfa:{settings.SECRET_KEY}".encode()).digest()
        key = base64.urlsafe_b64encode(digest).decode()
    return Fernet(key)


def _encrypt(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def _decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:  # pragma: no cover - key rotation misconfiguration
        raise MfaError("mfa_unavailable", "MFA is temporarily unavailable.") from exc


# ---------------------------------------------------------------------------
# MFA tokens (between password step and code step)
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class MfaTicket:
    user_id: uuid.UUID
    purpose: str  # "verify" | "enroll"
    jti: str
    token_version: int


def issue_mfa_token(user: User, spec: RealmSpec, purpose: str) -> str:
    now = int(datetime.now(UTC).timestamp())
    payload = {
        "iss": settings.JWT_ISSUER,
        "aud": spec.realm.value,
        "sub": str(user.pk),
        "typ": "mfa",
        "purpose": purpose,
        "ver": user.token_version,
        "jti": str(uuid7()),
        "iat": now,
        "exp": now + settings.MFA_TOKEN_TTL_SECONDS,
    }
    return jwt.encode(
        payload,
        _signing_key(),
        algorithm=settings.JWT_ALGORITHM,
        headers={"kid": settings.JWT_SIGNING_KEY_ID},
    )


def read_mfa_token(token: str, spec: RealmSpec, *, purpose: str) -> MfaTicket:
    try:
        header = jwt.get_unverified_header(token)
        key = _verification_keys().get(header.get("kid", ""))
        if key is None:
            raise MfaError("mfa_token_invalid", "Sign-in expired. Please start again.")
        data = jwt.decode(
            token,
            key,
            algorithms=[settings.JWT_ALGORITHM],
            audience=spec.realm.value,
            issuer=settings.JWT_ISSUER,
            options={"require": ["exp", "sub", "jti"]},
        )
    except jwt.InvalidTokenError as exc:
        raise MfaError("mfa_token_invalid", "Sign-in expired. Please start again.") from exc
    if data.get("typ") != "mfa" or data.get("purpose") != purpose:
        raise MfaError("mfa_token_invalid", "Sign-in expired. Please start again.")
    if cache.get(platform_key("mfa.used_jti", data["jti"])):
        raise MfaError("mfa_token_invalid", "Sign-in expired. Please start again.")
    return MfaTicket(
        user_id=uuid.UUID(data["sub"]),
        purpose=purpose,
        jti=data["jti"],
        token_version=int(data.get("ver", 0)),
    )


def consume_mfa_token(ticket: MfaTicket) -> None:
    cache.set(platform_key("mfa.used_jti", ticket.jti), 1, settings.MFA_TOKEN_TTL_SECONDS + 60)


# ---------------------------------------------------------------------------
# Enrolment / verification
# ---------------------------------------------------------------------------
def _issuer() -> str:
    from apps.platform_ops.services import get_setting

    return str(get_setting("platform.name"))


def start_enrollment(user: User) -> tuple[str, str]:
    secret = pyotp.random_base32()
    user.mfa_pending_secret = _encrypt(secret)
    user.save(update_fields=["mfa_pending_secret", "updated_at"])
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=_issuer())
    return secret, uri


def _hash_code(code: str) -> str:
    normalized = code.replace("-", "").replace(" ", "").lower()
    return hashlib.sha256(normalized.encode()).hexdigest()


def _totp_ok(user: User, secret: str, code: str) -> bool:
    totp = pyotp.TOTP(secret)
    code = code.replace(" ", "")
    if not (code.isdigit() and len(code) == 6):
        return False
    now = timezone.now()
    for offset in (-1, 0, 1):  # tolerate 30 s of clock drift either way
        step = int(now.timestamp()) // totp.interval + offset
        if secrets.compare_digest(totp.at(step * totp.interval), code):
            key = platform_key("mfa.last_step", str(user.pk))
            last = cache.get(key)
            if last is not None and step <= int(last):
                return False  # replayed code
            cache.set(key, step, totp.interval * 4)
            return True
    return False


def confirm_enrollment(user: User, code: str) -> list[str]:
    if not user.mfa_pending_secret:
        raise MfaError("mfa_not_started", "Start MFA setup first.")
    secret = _decrypt(user.mfa_pending_secret)
    if not _totp_ok(user, secret, code):
        raise MfaError("mfa_code_invalid", "That code is not valid. Try the latest one.")
    user.mfa_secret = user.mfa_pending_secret
    user.mfa_pending_secret = ""
    user.mfa_enabled_at = timezone.now()
    user.save(update_fields=["mfa_secret", "mfa_pending_secret", "mfa_enabled_at", "updated_at"])
    return regenerate_recovery_codes(user)


def regenerate_recovery_codes(user: User) -> list[str]:
    MfaRecoveryCode.objects.filter(user=user).delete()
    codes = [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(RECOVERY_CODE_COUNT)]
    MfaRecoveryCode.objects.bulk_create(
        [
            MfaRecoveryCode(user=user, tenant_id=user.tenant_id, code_hash=_hash_code(c))
            for c in codes
        ]
    )
    return codes


def verify(user: User, code: str) -> str:
    """Return "totp" or "recovery_code"; raise MfaError when invalid."""
    if not user.mfa_enabled:
        raise MfaError("mfa_not_enabled", "MFA is not enabled for this account.")
    if _totp_ok(user, _decrypt(user.mfa_secret), code):
        return "totp"
    recovery = (
        MfaRecoveryCode.objects.select_for_update()
        .filter(user=user, code_hash=_hash_code(code), used_at__isnull=True)
        .first()
    )
    if recovery is not None:
        recovery.used_at = timezone.now()
        recovery.save(update_fields=["used_at"])
        return "recovery_code"
    raise MfaError("mfa_code_invalid", "That code is not valid.")


def disable(user: User) -> None:
    user.mfa_secret = ""
    user.mfa_pending_secret = ""
    user.mfa_enabled_at = None
    user.save(update_fields=["mfa_secret", "mfa_pending_secret", "mfa_enabled_at", "updated_at"])
    MfaRecoveryCode.objects.filter(user=user).delete()


def mfa_required_for(user: User) -> bool:
    if not user.is_platform_staff:
        return False
    from apps.platform_ops.services import get_setting

    return bool(get_setting("security.platform_mfa_required"))


def remaining_recovery_codes(user: User) -> int:
    return MfaRecoveryCode.objects.filter(user=user, used_at__isnull=True).count()
