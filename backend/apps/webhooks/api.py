"""Outgoing webhooks (/api/v1/admin/webhooks). Every endpoint is 404 while the module is off."""

from __future__ import annotations

from typing import Any

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import TenantAdminAPIView
from apps.rbac.permissions import HasPermission
from apps.webhooks import services
from apps.webhooks.events import EVENTS
from apps.webhooks.models import WebhookDelivery, WebhookEndpoint
from core.api.exceptions import ApiError


def _raise(exc: services.WebhookError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


def _body(request: Request) -> dict[str, Any]:
    if not isinstance(request.data, dict):
        raise serializers.ValidationError({"non_field_errors": ["Expected an object."]})
    return dict(request.data)


class _Webhooks(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission(services.PERMISSION)()]

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        try:
            services.require_enabled()
        except services.WebhookError as exc:
            _raise(exc)

    def endpoint(self, endpoint_id: Any) -> WebhookEndpoint:
        try:
            return services.get_endpoint(endpoint_id)
        except services.WebhookError as exc:
            _raise(exc)
        raise AssertionError  # unreachable

    def delivery(self, delivery_id: Any) -> WebhookDelivery:
        try:
            return services.get_delivery(delivery_id)
        except services.WebhookError as exc:
            _raise(exc)
        raise AssertionError  # unreachable


class WebhookEventTypeSerializer(serializers.Serializer):
    type = serializers.CharField()
    description = serializers.CharField()


class WebhookEndpointSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    url = serializers.CharField()
    description = serializers.CharField()
    events = serializers.ListField(child=serializers.CharField())
    is_active = serializers.BooleanField()
    consecutive_failures = serializers.IntegerField()
    disabled_reason = serializers.CharField()
    disabled_at = serializers.DateTimeField(allow_null=True)
    created_at = serializers.DateTimeField()


class WebhookEndpointWithSecretSerializer(WebhookEndpointSerializer):
    secret = serializers.CharField(help_text="Shown only now. Use it to check signatures.")


class WebhookEndpointWriteSerializer(serializers.Serializer):
    url = serializers.CharField(required=False, max_length=500)
    description = serializers.CharField(required=False, allow_blank=True, max_length=200)
    events = serializers.ListField(child=serializers.CharField(), required=False)
    is_active = serializers.BooleanField(required=False)


class WebhookSecretSerializer(serializers.Serializer):
    secret = serializers.CharField()


class WebhookDeliverySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    endpoint = serializers.UUIDField(source="endpoint_id")
    endpoint_url = serializers.CharField(source="endpoint.url")
    event_id = serializers.UUIDField(source="event.id")
    event_type = serializers.CharField(source="event.type")
    status = serializers.ChoiceField(choices=WebhookDelivery.Status.choices)
    attempts = serializers.IntegerField()
    next_attempt_at = serializers.DateTimeField(allow_null=True)
    last_attempt_at = serializers.DateTimeField(allow_null=True)
    response_status = serializers.IntegerField(allow_null=True)
    error = serializers.CharField()
    duration_ms = serializers.IntegerField()
    created_at = serializers.DateTimeField()


class WebhookDeliveryDetailSerializer(WebhookDeliverySerializer):
    response_excerpt = serializers.CharField()
    payload = serializers.SerializerMethodField()

    def get_payload(self, obj: WebhookDelivery) -> dict[str, Any]:
        return services.envelope(obj.event)


class WebhookEventTypesView(_Webhooks):
    @extend_schema(responses={200: WebhookEventTypeSerializer(many=True)})
    def get(self, request: Request) -> Response:
        return Response([{"type": k, "description": v} for k, v in EVENTS.items()])


class WebhookEndpointsView(_Webhooks):
    @extend_schema(responses={200: WebhookEndpointSerializer(many=True)})
    def get(self, request: Request) -> Response:
        qs = WebhookEndpoint.objects.order_by("created_at")
        return Response(WebhookEndpointSerializer(qs, many=True).data)

    @extend_schema(
        request=WebhookEndpointWriteSerializer, responses={201: WebhookEndpointWithSecretSerializer}
    )
    def post(self, request: Request) -> Response:
        body = _body(request)
        WebhookEndpointWriteSerializer(data=body).is_valid(raise_exception=True)
        try:
            endpoint, secret = services.create_endpoint(request.user, body)
        except services.WebhookError as exc:
            _raise(exc)
        data = {**WebhookEndpointSerializer(endpoint).data, "secret": secret}
        return Response(data, status=201)


class WebhookEndpointView(_Webhooks):
    @extend_schema(responses={200: WebhookEndpointSerializer})
    def get(self, request: Request, endpoint_id: Any) -> Response:
        return Response(WebhookEndpointSerializer(self.endpoint(endpoint_id)).data)

    @extend_schema(
        request=WebhookEndpointWriteSerializer, responses={200: WebhookEndpointSerializer}
    )
    def patch(self, request: Request, endpoint_id: Any) -> Response:
        endpoint = self.endpoint(endpoint_id)
        body = _body(request)
        WebhookEndpointWriteSerializer(data=body, partial=True).is_valid(raise_exception=True)
        try:
            endpoint = services.update_endpoint(request.user, endpoint, body)
        except services.WebhookError as exc:
            _raise(exc)
        return Response(WebhookEndpointSerializer(endpoint).data)

    @extend_schema(responses={204: None})
    def delete(self, request: Request, endpoint_id: Any) -> Response:
        services.delete_endpoint(request.user, self.endpoint(endpoint_id))
        return Response(status=204)


class WebhookEndpointRotateView(_Webhooks):
    @extend_schema(request=None, responses={200: WebhookSecretSerializer})
    def post(self, request: Request, endpoint_id: Any) -> Response:
        secret = services.rotate_secret(request.user, self.endpoint(endpoint_id))
        return Response({"secret": secret})


class WebhookEndpointTestView(_Webhooks):
    @extend_schema(request=None, responses={200: WebhookDeliveryDetailSerializer})
    def post(self, request: Request, endpoint_id: Any) -> Response:
        try:
            d = services.send_test(request.user, self.endpoint(endpoint_id))
        except services.WebhookError as exc:
            _raise(exc)
        return Response(WebhookDeliveryDetailSerializer(services.get_delivery(d.pk)).data)


class WebhookDeliveriesView(_Webhooks):
    @extend_schema(
        parameters=[
            OpenApiParameter("endpoint", str, required=False),
            OpenApiParameter(
                "status", str, enum=[c for c, _ in WebhookDelivery.Status.choices], required=False
            ),
            OpenApiParameter("event", str, required=False, description="Event type."),
        ],
        responses={200: WebhookDeliverySerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        qs = services.deliveries(dict(request.query_params.items()))[:200]
        return Response(WebhookDeliverySerializer(qs, many=True).data)


class WebhookDeliveryView(_Webhooks):
    @extend_schema(responses={200: WebhookDeliveryDetailSerializer})
    def get(self, request: Request, delivery_id: Any) -> Response:
        return Response(WebhookDeliveryDetailSerializer(self.delivery(delivery_id)).data)


class WebhookDeliveryResendView(_Webhooks):
    @extend_schema(request=None, responses={201: WebhookDeliverySerializer})
    def post(self, request: Request, delivery_id: Any) -> Response:
        try:
            d = services.resend(request.user, self.delivery(delivery_id))
        except services.WebhookError as exc:
            _raise(exc)
        return Response(WebhookDeliverySerializer(services.get_delivery(d.pk)).data, status=201)
