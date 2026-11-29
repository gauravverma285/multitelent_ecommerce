"""Refresh-token sessions with rotation and reuse detection.

* Refresh tokens are 384-bit random strings; only their SHA-256 is stored.
* Each refresh rotates: the old row is revoked (reason ``rotated``) and a new
  row in the same family is created.
* Presenting an already-rotated token is treated as theft: the whole family is
  revoked (reason ``reuse_detected``).
* Revoked session ids are pushed to the cache so access tokens bound to them
  stop working immediately (not only when they expire).
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime

from django.conf import settings
from django.db.models import F
from django.http import HttpRequest
from django.utils import timezone

from apps.accounts.models import AuthSession, User
from apps.accounts.realms import RealmSpec
from apps.audit import services as audit
from core.cache import PlatformCache
from core.net import client_ip

_revoked = PlatformCache("auth.revoked_sid")


class SessionError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _revocation_ttl() -> int:
    return int(settings.ACCESS_TOKEN_TTL.total_seconds()) + 60


def mark_revoked(session_id: uuid.UUID) -> None:
    _revoked.set(str(session_id), 1, _revocation_ttl())


def is_revoked(session_id: uuid.UUID) -> bool:
    return bool(_revoked.get(str(session_id)))


def _expiry(family_started_at: datetime) -> datetime:
    return min(
        timezone.now() + settings.REFRESH_TOKEN_TTL,
        family_started_at + settings.REFRESH_FAMILY_MAX_AGE,
    )


def create_session(
    user: User,
    spec: RealmSpec,
    request: HttpRequest | None,
    *,
    family_id: uuid.UUID | None = None,
    family_started_at: datetime | None = None,
) -> tuple[AuthSession, str]:
    raw = secrets.token_urlsafe(48)
    started = family_started_at or timezone.now()
    session = AuthSession(
        user=user,
        tenant_id=user.tenant_id,
        audience=spec.realm.value,
        family_started_at=started,
        refresh_token_hash=hash_token(raw),
        user_agent=(request.headers.get("User-Agent", "")[:512] if request else ""),
        ip_address=client_ip(request) if request else None,
        expires_at=_expiry(started),
    )
    if family_id is not None:
        session.family_id = family_id
    session.save()
    return session, raw


def rotate(raw: str, spec: RealmSpec, request: HttpRequest) -> tuple[User, AuthSession, str]:
    if not raw:
        raise SessionError("refresh_missing")
    # The tenant-scoped manager + RLS ensure a token from another tenant is "not found".
    session = (
        AuthSession.objects.select_for_update(of=("self",))
        .select_related("user")
        .filter(refresh_token_hash=hash_token(raw))
        .first()
    )
    if session is None:
        raise SessionError("refresh_invalid")
    if session.audience != spec.realm.value:
        raise SessionError("refresh_invalid")

    now = timezone.now()
    if session.revoked_at is not None:
        if session.revoke_reason == AuthSession.RevokeReason.ROTATED:
            revoke_family(session.family_id, AuthSession.RevokeReason.REUSE_DETECTED)
            audit.record(
                "auth.refresh_reuse_detected",
                target=session.user,
                changes={"family_id": str(session.family_id)},
                request=request,
            )
        raise SessionError("refresh_revoked")
    if session.expires_at <= now:
        raise SessionError("refresh_expired")

    user = session.user
    if not user.is_active:
        raise SessionError("account_disabled")

    new_session, new_raw = create_session(
        user,
        spec,
        request,
        family_id=session.family_id,
        family_started_at=session.family_started_at,
    )
    session.revoked_at = now
    session.revoke_reason = AuthSession.RevokeReason.ROTATED
    session.last_used_at = now
    session.replaced_by = new_session
    session.save(update_fields=["revoked_at", "revoke_reason", "last_used_at", "replaced_by"])
    return user, new_session, new_raw


def revoke_session(session: AuthSession, reason: str) -> None:
    if session.revoked_at is None:
        session.revoked_at = timezone.now()
        session.revoke_reason = reason
        session.save(update_fields=["revoked_at", "revoke_reason"])
    mark_revoked(session.pk)


def revoke_family(family_id: uuid.UUID, reason: str) -> None:
    ids = list(AuthSession.objects.filter(family_id=family_id).values_list("pk", flat=True))
    AuthSession.objects.filter(family_id=family_id, revoked_at__isnull=True).update(
        revoked_at=timezone.now(), revoke_reason=reason
    )
    for sid in ids:
        mark_revoked(sid)


def revoke_all_for_user(user: User, reason: str) -> None:
    """Revoke every session and invalidate every outstanding access token."""
    active = AuthSession.objects.filter(user=user, revoked_at__isnull=True)
    for sid in active.values_list("pk", flat=True):
        mark_revoked(sid)
    active.update(revoked_at=timezone.now(), revoke_reason=reason)
    User.objects.filter(pk=user.pk).update(token_version=F("token_version") + 1)
    user.refresh_from_db(fields=["token_version"])
