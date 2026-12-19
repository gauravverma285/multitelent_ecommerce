"""Authentication endpoints, shared by all realms.

Concrete per-realm classes at the bottom bind each generic view to a realm.

Failures that must be persisted (failed-login audit, refresh-reuse revocation)
are returned as responses rather than raised, because raised API exceptions
roll back the request transaction.
"""

from __future__ import annotations

import secrets
from typing import Any, ClassVar

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts import services
from apps.accounts.api import serializers as s
from apps.accounts.api.base import (
    PlatformAPIView,
    RealmViewMixin,
    SellerAPIView,
    StoreAPIView,
    TenantAdminAPIView,
)
from apps.accounts.authentication import enforce_csrf_for_cookie_request
from apps.accounts.models import AuthSession, User
from apps.accounts.realms import CSRF_COOKIE, REALMS, RealmSpec
from apps.accounts.sessions import (
    SessionError,
    create_session,
    hash_token,
    revoke_all_for_user,
    revoke_session,
    rotate,
)
from apps.accounts.tokens import issue_access_token
from apps.audit import services as audit
from apps.rbac.selectors import effective_permissions
from core.middleware.request_id import get_request_id


def problem(status_code: int, code: str, detail: str) -> Response:
    return Response(
        {
            "type": f"urn:problem:{code}",
            "code": code,
            "detail": detail,
            "fields": {},
            "request_id": get_request_id(),
        },
        status=status_code,
    )


def password_problem(field: str, exc: DjangoValidationError) -> Response:
    return Response(
        {
            "type": "urn:problem:validation_error",
            "code": "validation_error",
            "detail": "One or more fields are invalid.",
            "fields": {field: list(exc.messages)},
            "request_id": get_request_id(),
        },
        status=status.HTTP_400_BAD_REQUEST,
    )


_STATUS_FOR = {
    "invalid_credentials": 401,
    "account_disabled": 403,
    "too_many_attempts": 429,
    "email_taken": 409,
    "token_invalid": 400,
}


# ---------------------------------------------------------------------------
# Cookie helpers
# ---------------------------------------------------------------------------
def _set_auth_cookies(response: Response, spec: RealmSpec, access: str, refresh: str) -> None:
    common: dict[str, Any] = {
        "secure": settings.AUTH_COOKIE_SECURE,
        "samesite": settings.AUTH_COOKIE_SAMESITE,
    }
    response.set_cookie(
        spec.access_cookie,
        access,
        httponly=True,
        path="/",
        max_age=int(settings.ACCESS_TOKEN_TTL.total_seconds()),
        **common,
    )
    response.set_cookie(
        spec.refresh_cookie,
        refresh,
        httponly=True,
        path=spec.refresh_cookie_path,
        max_age=int(settings.REFRESH_TOKEN_TTL.total_seconds()),
        **common,
    )
    # Double-submit CSRF token, readable by the web app's JavaScript.
    response.set_cookie(
        CSRF_COOKIE,
        secrets.token_urlsafe(32),
        httponly=False,
        path="/",
        max_age=int(settings.REFRESH_TOKEN_TTL.total_seconds()),
        **common,
    )


def _clear_auth_cookies(response: Response, spec: RealmSpec) -> None:
    response.delete_cookie(spec.access_cookie, path="/", samesite=settings.AUTH_COOKIE_SAMESITE)
    response.delete_cookie(
        spec.refresh_cookie, path=spec.refresh_cookie_path, samesite=settings.AUTH_COOKIE_SAMESITE
    )


def token_response(
    spec: RealmSpec,
    user: User,
    session: AuthSession,
    raw_refresh: str,
    transport: str,
    status_code: int = status.HTTP_200_OK,
) -> Response:
    access, ttl = issue_access_token(user, session)
    body: dict[str, Any] = {
        "token_type": "Bearer",
        "expires_in": ttl,
        "user": s.UserSerializer(user).data,
    }
    if transport == s.TokenTransport.BODY:
        body["access_token"] = access
        body["refresh_token"] = raw_refresh
    response = Response(body, status=status_code)
    if transport == s.TokenTransport.COOKIE:
        _set_auth_cookies(response, spec, access, raw_refresh)
    response["Cache-Control"] = "no-store"
    return response


class _PublicAuthView(RealmViewMixin):
    """Unauthenticated auth endpoint (login, refresh...)."""

    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]
    throttle_classes: ClassVar[list] = [ScopedRateThrottle]

    @property
    def spec(self) -> RealmSpec:
        return REALMS[self.auth_realm]


# ---------------------------------------------------------------------------
# Generic views
# ---------------------------------------------------------------------------
class LoginView(_PublicAuthView):
    throttle_scope = "auth_login"

    @extend_schema(request=s.LoginSerializer, responses={200: s.TokenResponseSerializer})
    def post(self, request: Request) -> Response:
        data = s.LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            user = services.authenticate_credentials(
                self.spec,
                data.validated_data["email"],
                data.validated_data["password"],
                request._request,
            )
        except services.AuthError as exc:
            return problem(_STATUS_FOR.get(exc.code, 401), exc.code, exc.detail)
        challenge = self.second_factor_challenge(user)
        if challenge is not None:
            return challenge
        session, raw = create_session(user, self.spec, request._request)
        return token_response(self.spec, user, session, raw, data.validated_data["token_transport"])

    def second_factor_challenge(self, user: User) -> Response | None:
        """Realms with MFA return a challenge instead of tokens (see PlatformLoginView)."""
        return None


class RefreshView(_PublicAuthView):
    throttle_scope = "auth_refresh"

    @extend_schema(request=s.RefreshSerializer, responses={200: s.TokenResponseSerializer})
    def post(self, request: Request) -> Response:
        data = s.RefreshSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        raw = data.validated_data.get("refresh_token") or ""
        transport = s.TokenTransport.BODY
        if not raw:
            raw = request.COOKIES.get(self.spec.refresh_cookie, "")
            transport = s.TokenTransport.COOKIE
            if raw:
                enforce_csrf_for_cookie_request(request)
        try:
            user, session, new_raw = rotate(raw, self.spec, request._request)
        except SessionError as exc:
            response = problem(401, exc.code, "Your session has ended. Please sign in again.")
            if transport == s.TokenTransport.COOKIE:
                _clear_auth_cookies(response, self.spec)
            return response
        return token_response(self.spec, user, session, new_raw, transport)


class LogoutView(_PublicAuthView):
    throttle_scope = "auth_refresh"

    @extend_schema(request=s.RefreshSerializer, responses={204: None})
    def post(self, request: Request) -> Response:
        data = s.RefreshSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        raw = data.validated_data.get("refresh_token") or ""
        if not raw:
            raw = request.COOKIES.get(self.spec.refresh_cookie, "")
            if raw:
                enforce_csrf_for_cookie_request(request)
        session = (
            AuthSession.objects.select_related("user")
            .filter(refresh_token_hash=hash_token(raw), audience=self.spec.realm.value)
            .first()
            if raw
            else None
        )
        if session is not None:
            revoke_session(session, AuthSession.RevokeReason.LOGOUT)
            audit.record("auth.logout", actor=session.user, target=session.user, request=request)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        _clear_auth_cookies(response, self.spec)
        return response


class LogoutAllView(RealmViewMixin):
    @extend_schema(request=None, responses={204: None})
    def post(self, request: Request) -> Response:
        revoke_all_for_user(request.user, AuthSession.RevokeReason.LOGOUT_ALL)
        audit.record("auth.logout_all", actor=request.user, target=request.user, request=request)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        _clear_auth_cookies(response, REALMS[self.auth_realm])
        return response


class MeView(RealmViewMixin):
    include_permissions: ClassVar[bool] = True

    @extend_schema(responses={200: s.MeSerializer})
    def get(self, request: Request) -> Response:
        from apps.modules.services import enabled_module_codes

        tenant = getattr(request._request, "tenant", None)
        perms = sorted(effective_permissions(request.user)) if self.include_permissions else []
        body = {
            "user": s.UserSerializer(request.user).data,
            "tenant": (
                {"id": str(tenant.pk), "slug": tenant.slug, "name": tenant.name} if tenant else None
            ),
            "permissions": perms,
            "modules": sorted(enabled_module_codes()) if tenant else [],
        }
        return Response(body)


class PasswordChangeView(RealmViewMixin):
    throttle_classes: ClassVar[list] = [ScopedRateThrottle]
    throttle_scope = "auth_password"

    @extend_schema(request=s.PasswordChangeSerializer, responses={204: None})
    def post(self, request: Request) -> Response:
        data = s.PasswordChangeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            services.change_password(
                request.user,
                data.validated_data["current_password"],
                data.validated_data["new_password"],
                request._request,
            )
        except services.AuthError as exc:
            return problem(400, exc.code, exc.detail)
        except DjangoValidationError as exc:
            transaction.set_rollback(True)
            return password_problem("new_password", exc)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        _clear_auth_cookies(response, REALMS[self.auth_realm])
        return response


# ---------------------------------------------------------------------------
# Customer-only flows
# ---------------------------------------------------------------------------
class CustomerRegisterView(_PublicAuthView, StoreAPIView):
    throttle_scope = "auth_register"

    @extend_schema(request=s.RegisterSerializer, responses={201: s.TokenResponseSerializer})
    def post(self, request: Request) -> Response:
        data = s.RegisterSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        try:
            user = services.register_customer(
                email=v["email"],
                password=v["password"],
                first_name=v.get("first_name", ""),
                last_name=v.get("last_name", ""),
                phone=v.get("phone", ""),
                request=request._request,
            )
        except DjangoValidationError as exc:
            return password_problem("password", exc)
        except services.AuthError as exc:
            return problem(_STATUS_FOR.get(exc.code, 400), exc.code, exc.detail)
        from apps.referrals.services import COOKIE, on_signup

        on_signup(user, v.get("referral_code") or request.COOKIES.get(COOKIE, ""))
        session, raw = create_session(user, self.spec, request._request)
        return token_response(self.spec, user, session, raw, v["token_transport"], 201)


class CustomerVerifyEmailView(_PublicAuthView, StoreAPIView):
    throttle_scope = "auth_password"

    @extend_schema(request=s.TokenSerializer, responses={204: None})
    def post(self, request: Request) -> Response:
        data = s.TokenSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            services.verify_email(data.validated_data["token"], request._request)
        except services.AuthError as exc:
            return problem(400, exc.code, exc.detail)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ForgotPasswordView(_PublicAuthView):
    throttle_scope = "auth_password"

    @extend_schema(request=s.EmailSerializer, responses={202: None})
    def post(self, request: Request) -> Response:
        data = s.EmailSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.request_password_reset(self.spec, data.validated_data["email"], request._request)
        return Response(status=status.HTTP_202_ACCEPTED)


class ResetPasswordView(_PublicAuthView):
    throttle_scope = "auth_password"

    @extend_schema(request=s.PasswordResetSerializer, responses={204: None})
    def post(self, request: Request) -> Response:
        data = s.PasswordResetSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            services.reset_password(
                data.validated_data["token"],
                data.validated_data["new_password"],
                request._request,
            )
        except services.AuthError as exc:
            return problem(400, exc.code, exc.detail)
        except DjangoValidationError as exc:
            # Roll back token consumption so the user can retry with a stronger password.
            transaction.set_rollback(True)
            return password_problem("new_password", exc)
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Realm bindings
# ---------------------------------------------------------------------------
class PlatformLoginView(LoginView, PlatformAPIView):
    def second_factor_challenge(self, user: User) -> Response | None:
        from apps.accounts import mfa

        if user.mfa_enabled:
            purpose, flag = "verify", "mfa_required"
        elif mfa.mfa_required_for(user):
            purpose, flag = "enroll", "mfa_enrollment_required"
        else:
            return None
        response = Response(
            {
                flag: True,
                "mfa_token": mfa.issue_mfa_token(user, self.spec, purpose),
                "expires_in": settings.MFA_TOKEN_TTL_SECONDS,
            }
        )
        response["Cache-Control"] = "no-store"
        return response


class PlatformRefreshView(RefreshView, PlatformAPIView): ...


class PlatformLogoutView(LogoutView, PlatformAPIView): ...


class PlatformLogoutAllView(LogoutAllView, PlatformAPIView): ...


class PlatformMeView(MeView, PlatformAPIView): ...


class PlatformPasswordChangeView(PasswordChangeView, PlatformAPIView): ...


class StaffLoginView(LoginView, TenantAdminAPIView): ...


class StaffRefreshView(RefreshView, TenantAdminAPIView): ...


class StaffLogoutView(LogoutView, TenantAdminAPIView): ...


class StaffLogoutAllView(LogoutAllView, TenantAdminAPIView): ...


class StaffMeView(MeView, TenantAdminAPIView): ...


class StaffPasswordChangeView(PasswordChangeView, TenantAdminAPIView): ...


class CustomerLoginView(LoginView, StoreAPIView): ...


class CustomerRefreshView(RefreshView, StoreAPIView): ...


class CustomerLogoutView(LogoutView, StoreAPIView): ...


class CustomerLogoutAllView(LogoutAllView, StoreAPIView): ...


class CustomerPasswordChangeView(PasswordChangeView, StoreAPIView): ...


class CustomerForgotPasswordView(ForgotPasswordView, StoreAPIView): ...


class CustomerResetPasswordView(ResetPasswordView, StoreAPIView): ...


class StaffForgotPasswordView(ForgotPasswordView, TenantAdminAPIView): ...


class PlatformForgotPasswordView(ForgotPasswordView, PlatformAPIView): ...


class PlatformResetPasswordView(ResetPasswordView, PlatformAPIView): ...


class StaffResetPasswordView(ResetPasswordView, TenantAdminAPIView): ...


class CustomerMeView(MeView, StoreAPIView):
    include_permissions = False


class CustomerAccountDeleteView(StoreAPIView):
    """Delete the signed-in shopper's account (password required). Orders are kept, anonymised."""

    throttle_classes: ClassVar[list] = [ScopedRateThrottle]
    throttle_scope = "auth_password"

    @extend_schema(request=s.AccountDeleteSerializer, responses={204: None})
    def post(self, request: Request) -> Response:
        from apps.customers.deletion import AccountDeletionError, delete_customer_account

        data = s.AccountDeleteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            delete_customer_account(request.user, data.validated_data["password"], request._request)
        except AccountDeletionError as exc:
            return problem(400, exc.code, exc.detail)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        _clear_auth_cookies(response, REALMS[self.auth_realm])
        return response


# ---------------------------------------------------------------------------
# Sellers (Phase 9 marketplace)
# ---------------------------------------------------------------------------
class SellerLoginView(LoginView, SellerAPIView): ...


class SellerRefreshView(RefreshView, SellerAPIView): ...


class SellerLogoutView(LogoutView, SellerAPIView): ...


class SellerLogoutAllView(LogoutAllView, SellerAPIView): ...


class SellerMeView(MeView, SellerAPIView):
    include_permissions = False


class SellerPasswordChangeView(PasswordChangeView, SellerAPIView): ...


class SellerForgotPasswordView(ForgotPasswordView, SellerAPIView): ...


class SellerResetPasswordView(ResetPasswordView, SellerAPIView): ...
