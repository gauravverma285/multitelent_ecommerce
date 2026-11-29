"""DRF authentication: one class for web (cookie) and mobile (Bearer) clients.

Checks, in order:
1. The view declares a realm; the token's audience must equal it.
2. Signature, issuer, expiry, key id.
3. Token tenant (``tid``) equals the tenant resolved from the Host header.
4. The user is loaded through the tenant-scoped manager (and RLS) and is active.
5. ``ver`` equals ``user.token_version`` (password change / logout-all).
6. The session id has not been revoked.
7. Cookie-borne tokens on unsafe methods require a matching CSRF header.
"""

from __future__ import annotations

import hmac
from typing import NoReturn

import structlog
from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.request import Request

from apps.accounts.models import User
from apps.accounts.realms import CSRF_COOKIE, CSRF_HEADER, REALMS, Realm
from apps.accounts.sessions import is_revoked
from apps.accounts.tokens import AccessClaims, InvalidToken, decode_access_token

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _fail(code: str, detail: str = "Authentication credentials are invalid.") -> NoReturn:
    raise exceptions.AuthenticationFailed(detail, code=code)


def view_realm(request: Request) -> Realm | None:
    view = (request.parser_context or {}).get("view")
    realm = getattr(view, "auth_realm", None)
    return Realm(realm) if realm else None


class JWTAuthentication(BaseAuthentication):
    www_authenticate_realm = "api"

    def authenticate_header(self, request: Request) -> str:
        return 'Bearer realm="api"'

    def authenticate(self, request: Request) -> tuple[User, AccessClaims] | None:
        realm = view_realm(request)
        if realm is None:
            return None
        spec = REALMS[realm]

        token, from_cookie = self._extract(request, spec.access_cookie)
        if token is None:
            return None

        try:
            claims = decode_access_token(token, audience=realm.value)
        except InvalidToken as exc:
            _fail(str(exc))

        tenant = getattr(request._request, "tenant", None)
        expected_tid = tenant.pk if tenant is not None else None
        if claims.tid != expected_tid or claims.ptype != spec.principal_type:
            _fail("token_wrong_tenant")

        user = User.objects.filter(pk=claims.sub).first()
        if user is None or user.principal_type != spec.principal_type:
            _fail("token_invalid")
        if not user.is_active:
            _fail("account_disabled", "This account is disabled.")
        if claims.ver != user.token_version or is_revoked(claims.sid):
            _fail("token_revoked")

        if from_cookie and request.method not in SAFE_METHODS:
            self._enforce_csrf(request)

        structlog.contextvars.bind_contextvars(user_id=str(user.pk))
        return user, claims

    @staticmethod
    def _extract(request: Request, cookie_name: str) -> tuple[str | None, bool]:
        header = get_authorization_header(request).split()
        if header:
            if header[0].lower() != b"bearer" or len(header) != 2:
                _fail("token_invalid", "Malformed Authorization header.")
            return header[1].decode("latin-1"), False
        cookie = request.COOKIES.get(cookie_name)
        if cookie:
            return cookie, True
        return None, False

    @staticmethod
    def _enforce_csrf(request: Request) -> None:
        cookie = request.COOKIES.get(CSRF_COOKIE, "")
        header = request.META.get(CSRF_HEADER, "")
        if not cookie or not header or not hmac.compare_digest(cookie, header):
            raise exceptions.PermissionDenied("CSRF token missing or invalid.", code="csrf_failed")


def enforce_csrf_for_cookie_request(request: Request) -> None:
    """For unauthenticated cookie endpoints (refresh/logout) that bypass authenticate()."""
    JWTAuthentication._enforce_csrf(request)
