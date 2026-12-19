"""Account services: credential checks, registration, password flows.

All functions run inside the request's tenant/platform context, so every
lookup is automatically limited to the current tenant (ORM + RLS).
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.utils import timezone

from apps.accounts.models import AuthSession, OneTimeToken, PrincipalType, User, UserManager
from apps.accounts.realms import RealmSpec
from apps.accounts.sessions import hash_token, revoke_all_for_user
from apps.audit import services as audit
from core.cache import platform_key, tenant_key
from core.tenant_context import current_tenant_id

# Pre-computed hash so failed lookups cost the same as real password checks.
_DUMMY_HASH = make_password(secrets.token_urlsafe(16))


class AuthError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


# ---------------------------------------------------------------------------
# Lockout (counts failures per realm + tenant + email; never reveals existence)
# ---------------------------------------------------------------------------
def _lockout_key(spec: RealmSpec, email: str) -> str:
    digest = hashlib.sha256(email.encode()).hexdigest()[:32]
    tid = current_tenant_id()
    if tid is None:
        return platform_key(f"auth.fail.{spec.realm.value}", digest)
    return tenant_key(f"auth.fail.{spec.realm.value}", digest, tenant_id=tid)


def _is_locked(spec: RealmSpec, email: str) -> bool:
    return int(cache.get(_lockout_key(spec, email), 0)) >= settings.LOGIN_LOCKOUT_THRESHOLD


def _register_failure(spec: RealmSpec, email: str) -> None:
    key = _lockout_key(spec, email)
    ttl = int(settings.LOGIN_LOCKOUT_WINDOW.total_seconds())
    if not cache.add(key, 1, ttl):
        try:
            cache.incr(key)
        except ValueError:
            cache.set(key, 1, ttl)


def _clear_failures(spec: RealmSpec, email: str) -> None:
    cache.delete(_lockout_key(spec, email))


def authenticate_credentials(
    spec: RealmSpec, email: str, password: str, request: HttpRequest
) -> User:
    email = UserManager.normalize_email(email)
    if _is_locked(spec, email):
        raise AuthError("too_many_attempts", "Too many failed attempts. Try again later.")

    user = User.objects.filter(email=email, principal_type=spec.principal_type).first()
    if user is None:
        check_password(password, _DUMMY_HASH)  # equalise timing
        _register_failure(spec, email)
        audit.record(
            "auth.login_failed",
            target_type="accounts.user",
            changes={"email": email, "realm": spec.realm.value},
            request=request,
        )
        raise AuthError("invalid_credentials", "Invalid email or password.")

    if not user.check_password(password):
        _register_failure(spec, email)
        audit.record("auth.login_failed", target=user, request=request)
        raise AuthError("invalid_credentials", "Invalid email or password.")

    if not user.is_active:
        raise AuthError("account_disabled", "This account is disabled.")

    _clear_failures(spec, email)
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])
    audit.record("auth.login", actor=user, target=user, request=request)
    return user


# ---------------------------------------------------------------------------
# Registration (customers)
# ---------------------------------------------------------------------------
def register_customer(
    *,
    email: str,
    password: str,
    first_name: str,
    last_name: str,
    phone: str,
    request: HttpRequest,
) -> User:
    user = User(
        principal_type=PrincipalType.CUSTOMER,
        email=UserManager.normalize_email(email),
        first_name=first_name,
        last_name=last_name,
        phone=phone,
    )
    validate_password(password, user)
    user.set_password(password)
    try:
        with transaction.atomic():
            user.save()
    except IntegrityError as exc:
        raise AuthError("email_taken", "An account with this email already exists.") from exc
    audit.record("auth.register", actor=user, target=user, request=request)
    send_email_verification(user)
    return user


# ---------------------------------------------------------------------------
# One-time tokens (email verification, password reset)
# ---------------------------------------------------------------------------
def issue_one_time_token(user: User, purpose: str, *, ttl: timedelta | None = None) -> str:
    raw = secrets.token_urlsafe(32)
    OneTimeToken.objects.filter(user=user, purpose=purpose, used_at__isnull=True).update(
        used_at=timezone.now()
    )
    OneTimeToken.objects.create(
        user=user,
        tenant_id=user.tenant_id,
        purpose=purpose,
        token_hash=hash_token(raw),
        expires_at=timezone.now() + (ttl or settings.ONE_TIME_TOKEN_TTL[purpose]),
    )
    return raw


def consume_one_time_token(raw: str, purpose: str) -> User:
    token = (
        OneTimeToken.objects.select_for_update(of=("self",))
        .select_related("user")
        .filter(token_hash=hash_token(raw or ""), purpose=purpose)
        .first()
    )
    if token is None or token.used_at is not None or token.expires_at <= timezone.now():
        raise AuthError("token_invalid", "This link is invalid or has expired.")
    token.used_at = timezone.now()
    token.save(update_fields=["used_at"])
    return token.user


def send_email_verification(user: User) -> None:
    from apps.notifications.tasks import send_account_email

    if user.tenant_id is None:
        return
    tenant_id, user_id = str(user.tenant_id), str(user.pk)
    transaction.on_commit(
        lambda: send_account_email.delay(
            tenant_id=tenant_id, user_id=user_id, purpose=OneTimeToken.Purpose.EMAIL_VERIFY
        )
    )


def verify_email(raw: str, request: HttpRequest) -> User:
    user = consume_one_time_token(raw, OneTimeToken.Purpose.EMAIL_VERIFY)
    if user.email_verified_at is None:
        user.email_verified_at = timezone.now()
        user.save(update_fields=["email_verified_at"])
    audit.record("auth.email_verified", actor=user, target=user, request=request)
    if user.principal_type == PrincipalType.CUSTOMER and user.tenant_id is not None:
        from apps.orders.services import attach_guest_orders

        attach_guest_orders(user)  # Phase 11: orders placed as a guest with this email
        from apps.loyalty.services import signup_bonus

        signup_bonus(user)  # Phase 14: once per customer, after the email is verified
        from apps.referrals.services import on_email_verified

        on_email_verified(user)  # Phase 14: an invited friend's welcome reward
    return user


def request_password_reset(spec: RealmSpec, email: str, request: HttpRequest) -> None:
    """Always succeeds from the caller's point of view (no account enumeration)."""
    from apps.notifications.tasks import send_account_email

    email = UserManager.normalize_email(email)
    user = User.objects.filter(email=email, principal_type=spec.principal_type).first()
    if user is None or not user.is_active:
        return
    audit.record("auth.password_reset_requested", target=user, request=request)
    if user.tenant_id is None:
        from apps.notifications.tasks import send_platform_account_email

        platform_user_id = str(user.pk)
        transaction.on_commit(
            lambda: send_platform_account_email.delay(
                user_id=platform_user_id, purpose=OneTimeToken.Purpose.PASSWORD_RESET
            )
        )
        return
    tenant_id, user_id = str(user.tenant_id), str(user.pk)
    transaction.on_commit(
        lambda: send_account_email.delay(
            tenant_id=tenant_id, user_id=user_id, purpose=OneTimeToken.Purpose.PASSWORD_RESET
        )
    )


def reset_password(raw: str, new_password: str, request: HttpRequest) -> User:
    user = consume_one_time_token(raw, OneTimeToken.Purpose.PASSWORD_RESET)
    _set_password(user, new_password)
    revoke_all_for_user(user, AuthSession.RevokeReason.PASSWORD_CHANGED)
    audit.record("auth.password_reset", actor=user, target=user, request=request)
    return user


def change_password(user: User, current: str, new_password: str, request: HttpRequest) -> None:
    if not user.check_password(current):
        raise AuthError("invalid_credentials", "Current password is incorrect.")
    _set_password(user, new_password)
    revoke_all_for_user(user, AuthSession.RevokeReason.PASSWORD_CHANGED)
    audit.record("auth.password_changed", actor=user, target=user, request=request)


def _set_password(user: User, new_password: str) -> None:
    validate_password(new_password, user)
    user.set_password(new_password)
    user.save(update_fields=["password", "updated_at"])
