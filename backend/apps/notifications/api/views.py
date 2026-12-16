"""Store admin: the store's own outgoing email (SMTP) settings. Customer and seller apps: push
notification devices and preferences."""

from __future__ import annotations

from typing import Any, ClassVar

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.api.base import SellerAPIView, StoreAPIView, TenantAdminAPIView
from apps.notifications import mail, push
from apps.notifications.models import DeviceToken, StoreEmailSettings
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


# ---------------------------------------------------------------------------
# Push notifications: device registration and preferences (customer and seller apps)
# ---------------------------------------------------------------------------


def _push_raise(exc: push.PushError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


class DeviceSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512)
    platform = serializers.ChoiceField(choices=DeviceToken.Platform.choices)


class DeviceTokenSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512)


class CustomerPreferencesSerializer(serializers.Serializer):
    order_updates = serializers.BooleanField(required=False)
    delivery = serializers.BooleanField(required=False)
    returns = serializers.BooleanField(required=False)


class SellerPreferencesSerializer(serializers.Serializer):
    seller_orders = serializers.BooleanField(required=False)
    payouts = serializers.BooleanField(required=False)
    products = serializers.BooleanField(required=False)
    email_seller_orders = serializers.BooleanField(required=False)
    email_payouts = serializers.BooleanField(required=False)
    email_products = serializers.BooleanField(required=False)


class _Devices(APIView):
    app: ClassVar[str]

    @extend_schema(request=DeviceSerializer, responses={204: None})
    def post(self, request: Request) -> Response:
        """Register (or refresh) this device's push token for the signed-in person."""
        DeviceSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            push.register_device(
                request.user, self.app, request.data.get("platform"), request.data.get("token")
            )
        except push.PushError as exc:
            _push_raise(exc)
        return Response(status=204)


class _DeviceUnregister(APIView):
    app: ClassVar[str]

    @extend_schema(request=DeviceTokenSerializer, responses={204: None})
    def post(self, request: Request) -> Response:
        """Stop pushes to this device (call before signing out)."""
        DeviceTokenSerializer(data=request.data).is_valid(raise_exception=True)
        push.unregister_device(request.user, self.app, request.data.get("token"))
        return Response(status=204)


class _Preferences(APIView):
    app: ClassVar[str]
    serializer: ClassVar[type[serializers.Serializer]]

    def get(self, request: Request) -> Response:
        return Response(push.preferences(request.user, self.app))

    def patch(self, request: Request) -> Response:
        data = self.serializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            return Response(push.update_preferences(request.user, self.app, data.validated_data))
        except push.PushError as exc:
            _push_raise(exc)
        raise AssertionError  # unreachable


class CustomerDevicesView(StoreAPIView, _Devices):
    app = DeviceToken.App.CUSTOMER


class CustomerDeviceUnregisterView(StoreAPIView, _DeviceUnregister):
    app = DeviceToken.App.CUSTOMER


@extend_schema(methods=["GET"], responses={200: CustomerPreferencesSerializer})
@extend_schema(
    methods=["PATCH"],
    request=CustomerPreferencesSerializer,
    responses={200: CustomerPreferencesSerializer},
)
class CustomerPreferencesView(StoreAPIView, _Preferences):
    app = DeviceToken.App.CUSTOMER
    serializer = CustomerPreferencesSerializer


class SellerDevicesView(SellerAPIView, _Devices):
    app = DeviceToken.App.SELLER


class SellerDeviceUnregisterView(SellerAPIView, _DeviceUnregister):
    app = DeviceToken.App.SELLER


@extend_schema(methods=["GET"], responses={200: SellerPreferencesSerializer})
@extend_schema(
    methods=["PATCH"],
    request=SellerPreferencesSerializer,
    responses={200: SellerPreferencesSerializer},
)
class SellerPreferencesView(SellerAPIView, _Preferences):
    app = DeviceToken.App.SELLER
    serializer = SellerPreferencesSerializer
