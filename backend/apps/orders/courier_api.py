"""Courier endpoints (Phase 13 step 6): booking from the admin order page, shipment actions,
delivery problems, the store's courier settings, and the couriers' push updates.

Admin: /api/v1/admin/orders/<id>/courier…, /api/v1/admin/orders/delivery-problems,
/api/v1/admin/integrations/courier-settings. Store domain: POST /api/v1/store/courier-updates.
"""

from __future__ import annotations

from typing import Any, ClassVar

from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.api.base import StoreAPIView, TenantAdminAPIView
from apps.integrations.api import CourierRateSerializer
from apps.orders import courier, services
from apps.orders.api import AdminOrderDetailSerializer, _body, _order_qs, _raise
from apps.orders.models import Order, Shipment
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------
class ParcelSerializer(serializers.Serializer):
    weight_g = serializers.IntegerField()
    length_cm = serializers.IntegerField()
    width_cm = serializers.IntegerField()
    height_cm = serializers.IntegerField()


class CourierQuoteRequestSerializer(serializers.Serializer):
    account = serializers.CharField(
        help_text='Courier account id (sellers: or "store" for the store\'s account).'
    )
    lines = serializers.DictField(
        child=serializers.IntegerField(),
        required=False,
        help_text="{order line id: quantity}; omit to ship everything left",
    )
    weight_g = serializers.IntegerField(required=False, allow_null=True)
    length_cm = serializers.IntegerField(required=False, allow_null=True)
    width_cm = serializers.IntegerField(required=False, allow_null=True)
    height_cm = serializers.IntegerField(required=False, allow_null=True)


class CourierQuoteSerializer(serializers.Serializer):
    rates = CourierRateSerializer(many=True)
    parcel = ParcelSerializer()
    cod_amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, help_text="Cash the courier collects (0 when prepaid)."
    )
    value = serializers.DecimalField(max_digits=12, decimal_places=2)


class CourierBookSerializer(CourierQuoteRequestSerializer):
    courier_code = serializers.CharField(
        required=False, allow_blank=True, help_text="From the rates; empty lets the courier choose."
    )
    charge = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True
    )
    pickup = serializers.BooleanField(default=True, help_text="Request the pickup straight away.")


class CourierLabelSerializer(serializers.Serializer):
    url = serializers.CharField()


class NdrActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["reattempt", "return"])
    comment = serializers.CharField(required=False, allow_blank=True, max_length=200)


class ReceiveReturnedSerializer(serializers.Serializer):
    restock = serializers.BooleanField(default=True)


class DeliveryProblemSerializer(serializers.Serializer):
    shipment = serializers.UUIDField(source="pk")
    number = serializers.CharField()
    order = serializers.UUIDField(source="order_id")
    order_number = serializers.CharField(source="order.number")
    customer = serializers.SerializerMethodField()
    status = serializers.CharField()
    status_label = serializers.CharField(source="get_status_display")
    carrier = serializers.CharField()
    tracking_number = serializers.CharField()
    provider_status = serializers.CharField()
    reason = serializers.SerializerMethodField(help_text="The courier's latest scan text.")
    updated_at = serializers.DateTimeField()

    def get_customer(self, obj: Shipment) -> str:
        return str((obj.order.shipping_address or {}).get("full_name") or "")

    def get_reason(self, obj: Shipment) -> str:
        scans = [e for e in obj.tracking.all() if e.source != "staff" and e.text]
        scans.sort(key=lambda e: e.at or e.created_at)
        return scans[-1].text if scans else obj.provider_status


class CourierSettingsSerializer(serializers.Serializer):
    default_account = serializers.UUIDField(source="default_account_id", allow_null=True)
    rates_at_checkout = serializers.BooleanField()
    checkout_pick = serializers.ChoiceField(choices=["cheapest", "fastest"])
    checkout_margin = serializers.DecimalField(max_digits=10, decimal_places=2)
    sellers_may_use_store_courier = serializers.BooleanField()
    callback_url_path = serializers.SerializerMethodField(
        help_text="Path of the push-update URL on the store's own domain."
    )

    def get_callback_url_path(self, obj: Any) -> str:
        return courier.RECEIVER_PATH


class CourierSettingsWriteSerializer(serializers.Serializer):
    default_account = serializers.UUIDField(required=False, allow_null=True)
    rates_at_checkout = serializers.BooleanField(required=False)
    checkout_pick = serializers.ChoiceField(choices=["cheapest", "fastest"], required=False)
    checkout_margin = serializers.DecimalField(max_digits=10, decimal_places=2, required=False)
    sellers_may_use_store_courier = serializers.BooleanField(required=False)


class CourierUpdateResultSerializer(serializers.Serializer):
    result = serializers.ChoiceField(choices=["applied", "ignored"])


# ---------------------------------------------------------------------------
# Admin: one order
# ---------------------------------------------------------------------------
class _OrderCourier(TenantAdminAPIView):
    permission = "orders.order.edit"

    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission(self.permission)()]

    def order(self, order_id: Any) -> Order:
        order = Order.objects.filter(pk=order_id).first()
        if order is None:
            raise ApiError("Order not found.", "not_found", 404)
        return order

    def shipment(self, order_id: Any, shipment_id: Any) -> Shipment:
        shipment = (
            Shipment.objects.select_related("order", "courier_account")
            .filter(order_id=order_id, pk=shipment_id)
            .first()
        )
        if shipment is None:
            raise ApiError("Shipment not found.", "not_found", 404)
        return shipment

    def detail(self, order_id: Any, status: int = 200) -> Response:
        order = _order_qs().get(pk=order_id)
        return Response(
            AdminOrderDetailSerializer(order, context={"staff": True}).data, status=status
        )


class OrderCourierRatesView(_OrderCourier):
    @extend_schema(request=CourierQuoteRequestSerializer, responses={200: CourierQuoteSerializer})
    def post(self, request: Request, order_id: Any) -> Response:
        body = _body(request)
        CourierQuoteRequestSerializer(data=body).is_valid(raise_exception=True)
        try:
            quote = courier.order_rates(self.order(order_id), body)
        except services.OrderError as exc:
            _raise(exc)
        return Response(CourierQuoteSerializer(quote).data)


class OrderCourierBookView(_OrderCourier):
    @extend_schema(request=CourierBookSerializer, responses={201: AdminOrderDetailSerializer})
    def post(self, request: Request, order_id: Any) -> Response:
        body = _body(request)
        CourierBookSerializer(data=body).is_valid(raise_exception=True)
        try:
            courier.book(request.user, self.order(order_id), body)
        except services.OrderError as exc:
            _raise(exc)
        return self.detail(order_id, 201)


class ShipmentPickupView(_OrderCourier):
    @extend_schema(request=None, responses={200: AdminOrderDetailSerializer})
    def post(self, request: Request, order_id: Any, shipment_id: Any) -> Response:
        try:
            courier.request_pickup(request.user, self.shipment(order_id, shipment_id))
        except services.OrderError as exc:
            _raise(exc)
        return self.detail(order_id)


class ShipmentCourierLabelView(_OrderCourier):
    permission = "orders.order.view"

    @extend_schema(request=None, responses={200: CourierLabelSerializer})
    def post(self, request: Request, order_id: Any, shipment_id: Any) -> Response:
        try:
            url = courier.label(self.shipment(order_id, shipment_id))
        except services.OrderError as exc:
            _raise(exc)
        return Response({"url": url})


class ShipmentCourierCancelView(_OrderCourier):
    @extend_schema(request=None, responses={200: AdminOrderDetailSerializer})
    def post(self, request: Request, order_id: Any, shipment_id: Any) -> Response:
        try:
            courier.cancel_booking(request.user, self.shipment(order_id, shipment_id))
        except services.OrderError as exc:
            _raise(exc)
        return self.detail(order_id)


class ShipmentTrackView(_OrderCourier):
    permission = "orders.order.view"

    @extend_schema(request=None, responses={200: AdminOrderDetailSerializer})
    def post(self, request: Request, order_id: Any, shipment_id: Any) -> Response:
        shipment = self.shipment(order_id, shipment_id)
        if shipment.courier_account_id is None:
            raise ApiError("This shipment was not booked with a courier.", "not_courier", 409)
        if not courier.track(shipment):
            raise ApiError(
                "The courier did not answer. Try again later.", "provider_unavailable", 502
            )
        return self.detail(order_id)


class ShipmentNdrView(_OrderCourier):
    @extend_schema(request=NdrActionSerializer, responses={200: AdminOrderDetailSerializer})
    def post(self, request: Request, order_id: Any, shipment_id: Any) -> Response:
        data = NdrActionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            courier.ndr_action(
                request.user,
                self.shipment(order_id, shipment_id),
                data.validated_data["action"],
                data.validated_data.get("comment", ""),
            )
        except services.OrderError as exc:
            _raise(exc)
        return self.detail(order_id)


class ShipmentReceivedBackView(_OrderCourier):
    @extend_schema(request=ReceiveReturnedSerializer, responses={200: AdminOrderDetailSerializer})
    def post(self, request: Request, order_id: Any, shipment_id: Any) -> Response:
        data = ReceiveReturnedSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            courier.receive_returned(
                request.user,
                self.shipment(order_id, shipment_id),
                data.validated_data["restock"],
            )
        except services.OrderError as exc:
            _raise(exc)
        return self.detail(order_id)


class DeliveryProblemsView(_OrderCourier):
    permission = "orders.order.view"

    @extend_schema(responses={200: DeliveryProblemSerializer(many=True)})
    def get(self, request: Request) -> Response:
        return Response(DeliveryProblemSerializer(courier.problems()[:200], many=True).data)


# ---------------------------------------------------------------------------
# Admin: courier settings
# ---------------------------------------------------------------------------
class CourierSettingsView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("integrations.account.manage_settings")()]

    @extend_schema(responses={200: CourierSettingsSerializer})
    def get(self, request: Request) -> Response:
        return Response(CourierSettingsSerializer(courier.courier_settings()).data)

    @extend_schema(
        request=CourierSettingsWriteSerializer, responses={200: CourierSettingsSerializer}
    )
    def patch(self, request: Request) -> Response:
        body = _body(request)
        CourierSettingsWriteSerializer(data=body, partial=True).is_valid(raise_exception=True)
        if body.get("default_account") is not None:
            body["default_account"] = str(body["default_account"])
        try:
            s = courier.update_settings(request.user, body)
        except services.OrderError as exc:
            _raise(exc)
        return Response(CourierSettingsSerializer(s).data)


# ---------------------------------------------------------------------------
# Store domain: the couriers' push updates
# ---------------------------------------------------------------------------
class CourierUpdatesView(StoreAPIView):
    """Shiprocket and Delhivery → us. Authenticated by the account's token in ``x-api-key``
    (the URL itself carries nothing: Shiprocket refuses URLs naming couriers)."""

    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]
    throttle_classes: ClassVar[list] = [ScopedRateThrottle]
    throttle_scope = "courier_updates"

    @extend_schema(request=None, responses={200: CourierUpdateResultSerializer})
    def post(self, request: Request) -> Response:
        raw = request._request.body
        if len(raw) > 256 * 1024:
            raise ApiError("Update too large.", "too_large", 413)
        try:
            result = courier.receive_update(raw, request.headers.get("x-api-key", "").strip())
        except services.OrderError as exc:
            raise ApiError(exc.detail, exc.code, exc.status) from exc
        return Response({"result": result})
