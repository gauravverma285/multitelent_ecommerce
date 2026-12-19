"""WhatsApp API: store admin settings, templates and message log; Meta's webhook and the
customer's choice on the store domain."""

from __future__ import annotations

from typing import Any, ClassVar

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import permissions, serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.api.base import StoreAPIView, TenantAdminAPIView
from apps.rbac.permissions import HasPermission
from apps.whatsapp import services
from apps.whatsapp.models import WhatsAppMessage
from core.api.exceptions import ApiError


def _raise(exc: services.WhatsAppServiceError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


def _body(request: Request) -> dict[str, Any]:
    return request.data if isinstance(request.data, dict) else {}


class WhatsAppEventSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()
    template = serializers.CharField(allow_blank=True)
    language = serializers.CharField()
    params = serializers.ListField(child=serializers.CharField())


class WhatsAppEventsSerializer(serializers.Serializer):
    order_confirmed = WhatsAppEventSerializer()
    shipped = WhatsAppEventSerializer()
    out_for_delivery = WhatsAppEventSerializer()
    delivered = WhatsAppEventSerializer()
    delivery_failed = WhatsAppEventSerializer()
    refund_issued = WhatsAppEventSerializer()


class WhatsAppChoiceSerializer(serializers.Serializer):
    code = serializers.CharField()
    label = serializers.CharField()


class WhatsAppSettingsSerializer(serializers.Serializer):
    account = serializers.UUIDField(allow_null=True)
    account_ready = serializers.BooleanField(
        help_text="The account passed its test and is enabled, so messages can be sent."
    )
    offer_at_checkout = serializers.BooleanField()
    events = WhatsAppEventsSerializer()
    callback_url_path = serializers.CharField(
        help_text="Path on the store's domain for the app's webhook (callback URL)."
    )
    verify_token = serializers.CharField(help_text="The verify token for Meta's app dashboard.")
    event_choices = WhatsAppChoiceSerializer(many=True)
    param_choices = WhatsAppChoiceSerializer(many=True)


class WhatsAppEventWriteSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(required=False)
    template = serializers.CharField(required=False, allow_blank=True, max_length=512)
    language = serializers.CharField(required=False, max_length=15)
    params = serializers.ListField(child=serializers.CharField(), required=False, max_length=10)


class WhatsAppSettingsWriteSerializer(serializers.Serializer):
    account = serializers.UUIDField(required=False, allow_null=True)
    offer_at_checkout = serializers.BooleanField(required=False)
    events = serializers.DictField(child=WhatsAppEventWriteSerializer(), required=False)


class WhatsAppTemplateSerializer(serializers.Serializer):
    name = serializers.CharField()
    language = serializers.CharField()
    category = serializers.CharField()
    body = serializers.CharField()
    params = serializers.IntegerField(help_text="How many {{n}} values the body needs.")


class WhatsAppMessageSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.number", default="")
    event_label = serializers.SerializerMethodField()
    status_label = serializers.CharField(source="get_status_display")

    class Meta:
        model = WhatsAppMessage
        fields = (
            "id",
            "order",
            "order_number",
            "phone",
            "event",
            "event_label",
            "template",
            "language",
            "status",
            "status_label",
            "error",
            "attempts",
            "created_at",
            "sent_at",
            "delivered_at",
            "read_at",
        )

    def get_event_label(self, obj: WhatsAppMessage) -> str:
        if obj.event == "campaign":
            return "Campaign"
        return services.EVENTS.get(obj.event, obj.event)


def _settings_data(s: Any) -> dict[str, Any]:
    return {
        **services.public_settings(s),
        "event_choices": [{"code": k, "label": v} for k, v in services.EVENTS.items()],
        "param_choices": [{"code": k, "label": v} for k, v in services.PARAMS.items()],
    }


class _Manage(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("integrations.account.manage_settings")()]


class WhatsAppSettingsView(_Manage):
    @extend_schema(responses={200: WhatsAppSettingsSerializer})
    def get(self, request: Request) -> Response:
        return Response(WhatsAppSettingsSerializer(_settings_data(services.get_settings())).data)

    @extend_schema(
        request=WhatsAppSettingsWriteSerializer, responses={200: WhatsAppSettingsSerializer}
    )
    def patch(self, request: Request) -> Response:
        body = dict(_body(request))
        WhatsAppSettingsWriteSerializer(data=body, partial=True).is_valid(raise_exception=True)
        if body.get("account") is not None:
            body["account"] = str(body["account"])
        try:
            s = services.update_settings(request.user, body)
        except services.WhatsAppServiceError as exc:
            _raise(exc)
        return Response(WhatsAppSettingsSerializer(_settings_data(s)).data)


class WhatsAppTemplatesView(_Manage):
    @extend_schema(responses={200: WhatsAppTemplateSerializer(many=True)})
    def get(self, request: Request) -> Response:
        try:
            rows = services.templates()
        except services.WhatsAppServiceError as exc:
            _raise(exc)
        return Response(
            WhatsAppTemplateSerializer(
                [
                    {
                        "name": t.name,
                        "language": t.language,
                        "category": t.category,
                        "body": t.body,
                        "params": t.params,
                    }
                    for t in rows
                ],
                many=True,
            ).data
        )


class WhatsAppMessagesView(TenantAdminAPIView):
    """The latest messages, newest first (optionally for one order)."""

    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("whatsapp.message.view")()]

    @extend_schema(
        parameters=[
            OpenApiParameter("order", OpenApiTypes.UUID, required=False),
            OpenApiParameter("status", str, required=False),
        ],
        responses={200: WhatsAppMessageSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        qs = WhatsAppMessage.objects.select_related("order")
        order = request.query_params.get("order")
        if order:
            if not services._uuid(order):
                raise ApiError("Unknown order.", "invalid", 400)
            qs = qs.filter(order_id=order)
        status = request.query_params.get("status")
        if status:
            qs = qs.filter(status=status)
        return Response(WhatsAppMessageSerializer(qs[:100], many=True).data)


# ---------------------------------------------------------------------------
# Store domain
# ---------------------------------------------------------------------------
class WhatsAppResultSerializer(serializers.Serializer):
    statuses = serializers.IntegerField()
    opt_outs = serializers.IntegerField()
    ignored = serializers.IntegerField()


class WhatsAppWebhookView(StoreAPIView):
    """Meta → us: the GET verification handshake and POSTed delivery receipts and replies,
    signed with the app secret (``X-Hub-Signature-256``)."""

    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]
    throttle_classes: ClassVar[list] = [ScopedRateThrottle]
    throttle_scope = "whatsapp_webhook"

    @extend_schema(
        parameters=[
            OpenApiParameter("hub.mode", str),
            OpenApiParameter("hub.verify_token", str),
            OpenApiParameter("hub.challenge", str),
        ],
        responses={200: OpenApiTypes.STR},
    )
    def get(self, request: Request) -> HttpResponse:
        q = request.query_params
        try:
            challenge = services.verify_subscription(
                q.get("hub.mode", ""), q.get("hub.verify_token", ""), q.get("hub.challenge", "")
            )
        except services.WhatsAppServiceError as exc:
            _raise(exc)
        return HttpResponse(challenge, content_type="text/plain")

    @extend_schema(request=None, responses={200: WhatsAppResultSerializer})
    def post(self, request: Request) -> Response:
        raw = request._request.body
        if len(raw) > 1024 * 1024:
            raise ApiError("Update too large.", "too_large", 413)
        try:
            counts = services.receive(raw, request.headers.get("X-Hub-Signature-256", ""))
        except services.WhatsAppServiceError as exc:
            if exc.status == 401:
                # Answered without raising, so the rejected call stays in the account's log
                # (a wrong app secret shows up there).
                return Response(
                    {
                        "type": "urn:problem:unauthorized",
                        "code": exc.code,
                        "detail": exc.detail,
                        "fields": {},
                    },
                    status=401,
                )
            _raise(exc)
        return Response(WhatsAppResultSerializer(counts).data)


class CustomerWhatsAppSerializer(serializers.Serializer):
    offered = serializers.BooleanField(help_text="The store sends order updates on WhatsApp.")
    opted_in = serializers.BooleanField()
    phone = serializers.CharField()


class CustomerWhatsAppWriteSerializer(serializers.Serializer):
    opted_in = serializers.BooleanField()
    phone = serializers.CharField(required=False, allow_blank=True, max_length=32)


class CustomerWhatsAppView(StoreAPIView):
    """The signed-in customer's choice about order updates on WhatsApp."""

    @extend_schema(responses={200: CustomerWhatsAppSerializer})
    def get(self, request: Request) -> Response:
        return Response(CustomerWhatsAppSerializer(services.customer_choice(request.user)).data)

    @extend_schema(
        request=CustomerWhatsAppWriteSerializer, responses={200: CustomerWhatsAppSerializer}
    )
    def patch(self, request: Request) -> Response:
        CustomerWhatsAppWriteSerializer(data=_body(request)).is_valid(raise_exception=True)
        try:
            data = services.update_customer_choice(request.user, _body(request))
        except services.WhatsAppServiceError as exc:
            _raise(exc)
        return Response(CustomerWhatsAppSerializer(data).data)
