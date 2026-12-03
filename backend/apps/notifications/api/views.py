"""Store admin: the store's own outgoing email (SMTP) settings."""

from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import TenantAdminAPIView
from apps.notifications import mail
from apps.notifications.models import StoreEmailSettings
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError

PERMISSION = "tenant.email.manage_settings"


def _raise(exc: mail.EmailSettingsError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


class EmailSettingsSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()
    host = serializers.CharField(allow_blank=True)
    port = serializers.IntegerField()
    security = serializers.ChoiceField(choices=StoreEmailSettings.Security.choices)
    username = serializers.CharField(allow_blank=True)
    password_set = serializers.BooleanField()
    from_email = serializers.CharField(allow_blank=True)
    from_name = serializers.CharField(allow_blank=True)
    reply_to = serializers.CharField(allow_blank=True)
    last_tested_at = serializers.DateTimeField(allow_null=True)
    last_test_ok = serializers.BooleanField(allow_null=True)
    last_error = serializers.CharField(allow_blank=True)
    last_error_at = serializers.DateTimeField(allow_null=True)
    platform_sender = serializers.CharField()


class EmailSettingsWriteSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(required=False)
    host = serializers.CharField(required=False, allow_blank=True, max_length=253)
    port = serializers.IntegerField(required=False)
    security = serializers.ChoiceField(choices=StoreEmailSettings.Security.choices, required=False)
    username = serializers.CharField(required=False, allow_blank=True, max_length=254)
    password = serializers.CharField(
        required=False, allow_blank=True, write_only=True, max_length=256, trim_whitespace=False
    )
    from_email = serializers.CharField(required=False, allow_blank=True, max_length=254)
    from_name = serializers.CharField(required=False, allow_blank=True, max_length=100)
    reply_to = serializers.CharField(required=False, allow_blank=True, max_length=254)


def _payload(s: StoreEmailSettings) -> dict[str, Any]:
    return EmailSettingsSerializer(mail.public_settings(s)).data


class EmailSettingsView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission(PERMISSION)()]

    @extend_schema(responses={200: EmailSettingsSerializer})
    def get(self, request: Request) -> Response:
        return Response(_payload(mail.settings_for_tenant()))

    @extend_schema(request=EmailSettingsWriteSerializer, responses={200: EmailSettingsSerializer})
    def patch(self, request: Request) -> Response:
        data = EmailSettingsWriteSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        try:
            s = mail.update_settings(request.user, dict(data.validated_data))
        except mail.EmailSettingsError as exc:
            _raise(exc)
        return Response(_payload(s))


class EmailSettingsTestView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission(PERMISSION)()]

    @extend_schema(request=None, responses={200: EmailSettingsSerializer})
    def post(self, request: Request) -> Response:
        try:
            s = mail.send_test_email(request.user)
        except mail.EmailSettingsError as exc:
            _raise(exc)
        return Response(_payload(s))
