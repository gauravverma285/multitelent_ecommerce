"""MFA endpoints for the platform realm (/api/v1/platform/auth/mfa/...)."""

from __future__ import annotations

from typing import ClassVar

from drf_spectacular.utils import extend_schema
from rest_framework import permissions, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts import mfa
from apps.accounts.api import serializers as s
from apps.accounts.api.base import IsRealmPrincipal, PlatformAPIView
from apps.accounts.api.views import problem, token_response
from apps.accounts.models import AuthSession, User
from apps.accounts.sessions import create_session, revoke_all_for_user
from apps.audit import services as audit
from core.cache import PlatformCache

_failures = PlatformCache("mfa.failures")
MAX_FAILURES = 5
FAILURE_WINDOW = 15 * 60


def _mfa_problem(exc: mfa.MfaError) -> Response:
    code = status.HTTP_401_UNAUTHORIZED if exc.code == "mfa_token_invalid" else 400
    return problem(code, exc.code, exc.detail)


def _locked(user: User) -> bool:
    return int(_failures.get(str(user.pk), 0)) >= MAX_FAILURES


def _fail(user: User, request: Request) -> None:
    _failures.incr(str(user.pk), FAILURE_WINDOW)
    audit.record("auth.mfa_failed", target=user, request=request._request)


def _user_for(ticket: mfa.MfaTicket) -> User | None:
    user = User.objects.filter(pk=ticket.user_id).first()
    if user is None or not user.is_active or user.token_version != ticket.token_version:
        return None
    return user


class _MfaPublicView(PlatformAPIView):
    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]
    throttle_classes: ClassVar[list] = [ScopedRateThrottle]
    throttle_scope = "auth_login"


class MfaVerifyView(_MfaPublicView):
    """Second step of sign-in for users with MFA enabled."""

    @extend_schema(request=s.MfaVerifySerializer, responses={200: s.TokenResponseSerializer})
    def post(self, request: Request) -> Response:
        data = s.MfaVerifySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        spec = self._spec()
        try:
            ticket = mfa.read_mfa_token(data.validated_data["mfa_token"], spec, purpose="verify")
        except mfa.MfaError as exc:
            return _mfa_problem(exc)
        user = _user_for(ticket)
        if user is None:
            return problem(401, "mfa_token_invalid", "Sign-in expired. Please start again.")
        if _locked(user):
            return problem(429, "too_many_attempts", "Too many invalid codes. Try again later.")
        try:
            method = mfa.verify(user, data.validated_data["code"])
        except mfa.MfaError as exc:
            _fail(user, request)
            return _mfa_problem(exc)
        mfa.consume_mfa_token(ticket)
        _failures.delete(str(user.pk))
        audit.record(
            "auth.mfa_verified",
            actor=user,
            target=user,
            changes={"method": method},
            request=request._request,
        )
        session, raw = create_session(user, spec, request._request)
        return token_response(spec, user, session, raw, data.validated_data["token_transport"])

    def _spec(self):  # type: ignore[no-untyped-def]
        from apps.accounts.realms import REALMS

        return REALMS[self.auth_realm]


class MfaEnrollStartView(PlatformAPIView):
    """Begin enrolment: signed in, or with an enrolment mfa_token from login."""

    authentication_classes = PlatformAPIView.authentication_classes
    permission_classes: ClassVar[list] = [permissions.AllowAny]
    throttle_classes: ClassVar[list] = [ScopedRateThrottle]
    throttle_scope = "auth_login"

    @extend_schema(
        request=s.MfaEnrollStartSerializer, responses={200: s.MfaEnrollStartResponseSerializer}
    )
    def post(self, request: Request) -> Response:
        data = s.MfaEnrollStartSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = _resolve_enrolling_user(request, data.validated_data.get("mfa_token") or "", self)
        if isinstance(user, Response):
            return user
        if user.mfa_enabled:
            return problem(409, "mfa_already_enabled", "MFA is already enabled.")
        secret, uri = mfa.start_enrollment(user)
        response = Response({"secret": secret, "otpauth_uri": uri})
        response["Cache-Control"] = "no-store"
        return response


class MfaEnrollConfirmView(PlatformAPIView):
    authentication_classes = PlatformAPIView.authentication_classes
    permission_classes: ClassVar[list] = [permissions.AllowAny]
    throttle_classes: ClassVar[list] = [ScopedRateThrottle]
    throttle_scope = "auth_login"

    @extend_schema(
        request=s.MfaEnrollConfirmSerializer,
        responses={200: s.MfaEnrollConfirmResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        from apps.accounts.realms import REALMS

        data = s.MfaEnrollConfirmSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        raw_token = data.validated_data.get("mfa_token") or ""
        user = _resolve_enrolling_user(request, raw_token, self)
        if isinstance(user, Response):
            return user
        if _locked(user):
            return problem(429, "too_many_attempts", "Too many invalid codes. Try again later.")
        try:
            codes = mfa.confirm_enrollment(user, data.validated_data["code"])
        except mfa.MfaError as exc:
            _fail(user, request)
            return _mfa_problem(exc)
        _failures.delete(str(user.pk))
        audit.record("auth.mfa_enabled", actor=user, target=user, request=request._request)

        if not raw_token:
            response = Response({"recovery_codes": codes})
        else:
            # Enrolment during sign-in completes the sign-in.
            mfa.consume_mfa_token(
                mfa.read_mfa_token(raw_token, REALMS[self.auth_realm], purpose="enroll")
            )
            spec = REALMS[self.auth_realm]
            session, raw = create_session(user, spec, request._request)
            response = token_response(
                spec, user, session, raw, data.validated_data["token_transport"]
            )
            response.data = {**response.data, "recovery_codes": codes}
        response["Cache-Control"] = "no-store"
        return response


class MfaDisableView(PlatformAPIView):
    permission_classes: ClassVar[list] = [IsRealmPrincipal]

    @extend_schema(request=s.MfaDisableSerializer, responses={204: None})
    def post(self, request: Request) -> Response:
        data = s.MfaDisableSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user: User = request.user
        if mfa.mfa_required_for(user):
            return problem(409, "mfa_required", "MFA is mandatory for platform staff.")
        if not user.check_password(data.validated_data["password"]):
            return problem(400, "invalid_credentials", "Current password is incorrect.")
        try:
            mfa.verify(user, data.validated_data["code"])
        except mfa.MfaError as exc:
            _fail(user, request)
            return _mfa_problem(exc)
        mfa.disable(user)
        # Treat like a credential change: end every other session.
        revoke_all_for_user(user, AuthSession.RevokeReason.ADMIN)
        audit.record("auth.mfa_disabled", actor=user, target=user, request=request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _resolve_enrolling_user(request: Request, raw_token: str, view: PlatformAPIView):  # type: ignore[no-untyped-def]
    """Enrolment is allowed for a signed-in platform user, or with an enrolment mfa_token."""
    from apps.accounts.realms import REALMS

    if raw_token:
        try:
            ticket = mfa.read_mfa_token(raw_token, REALMS[view.auth_realm], purpose="enroll")
        except mfa.MfaError as exc:
            return _mfa_problem(exc)
        user = _user_for(ticket)
        if user is None:
            return problem(401, "mfa_token_invalid", "Sign-in expired. Please start again.")
        return user
    if request.user and request.user.is_authenticated:
        return request.user
    return problem(401, "not_authenticated", "Authentication credentials were not provided.")
