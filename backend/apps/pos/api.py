"""Point of sale API (/api/v1/admin/pos). Every endpoint answers 404 while the module is off."""

from __future__ import annotations

from typing import Any

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import TenantAdminAPIView
from apps.orders.documents import receipt_pdf
from apps.orders.models import Order
from apps.pos import services
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError


def _raise(exc: services.PosError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


def _body(request: Request) -> dict[str, Any]:
    if not isinstance(request.data, dict):
        raise serializers.ValidationError({"non_field_errors": ["Expected an object."]})
    return dict(request.data)


class _Pos(TenantAdminAPIView):
    permission: str = "pos.sale.create"

    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission(self.permission)()]

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        try:
            services.require_enabled()
        except services.PosError as exc:
            _raise(exc)


class PosLocationSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    type = serializers.CharField()


class PosContextSerializer(serializers.Serializer):
    locations = PosLocationSerializer(many=True)
    payment_methods = serializers.ListField(child=serializers.CharField())


class PosItemSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    product = serializers.CharField()
    label = serializers.CharField()
    sku = serializers.CharField()
    barcode = serializers.CharField(allow_blank=True)
    price = serializers.DecimalField(max_digits=12, decimal_places=2)
    track_inventory = serializers.BooleanField()
    available = serializers.IntegerField(allow_null=True)
    exact = serializers.BooleanField()


class PosLineInSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    quantity = serializers.IntegerField(min_value=1, max_value=999)


class PosQuoteInSerializer(serializers.Serializer):
    location = serializers.UUIDField()
    lines = PosLineInSerializer(many=True)
    customer_email = serializers.CharField(required=False, allow_blank=True)
    coupon_code = serializers.CharField(required=False, allow_blank=True)


class PosSaleInSerializer(PosQuoteInSerializer):
    payment_method = serializers.ChoiceField(choices=["cash", "upi", "card"])
    cash_tendered = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    payment_reference = serializers.CharField(
        required=False, allow_blank=True, help_text="UPI / terminal reference (no card data)."
    )


class PosQuoteLineSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    product = serializers.CharField()
    label = serializers.CharField()
    sku = serializers.CharField()
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2)
    quantity = serializers.IntegerField()
    line_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    discount = serializers.DecimalField(max_digits=12, decimal_places=2)
    available = serializers.IntegerField(allow_null=True)


class PosQuoteSerializer(serializers.Serializer):
    lines = PosQuoteLineSerializer(many=True)
    subtotal = serializers.DecimalField(max_digits=12, decimal_places=2)
    discount_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    total = serializers.DecimalField(max_digits=12, decimal_places=2)
    coupon = serializers.CharField()
    customer_email = serializers.CharField()


class PosSaleSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    total = serializers.DecimalField(max_digits=12, decimal_places=2)
    payment_method = serializers.CharField()
    change_due = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    location = serializers.CharField()
    created_at = serializers.DateTimeField()


class PosContextView(_Pos):
    @extend_schema(responses={200: PosContextSerializer})
    def get(self, request: Request) -> Response:
        return Response(
            PosContextSerializer(
                {
                    "locations": [
                        {"id": x.pk, "name": x.name, "type": x.type} for x in services.locations()
                    ],
                    "payment_methods": list(services.TENDERS),
                }
            ).data
        )


class PosLookupView(_Pos):
    @extend_schema(
        parameters=[
            OpenApiParameter("q", OpenApiTypes.STR, description="Barcode, SKU or name"),
            OpenApiParameter("location", OpenApiTypes.UUID),
        ],
        responses={200: PosItemSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        try:
            loc = services._location(request.query_params.get("location"))
        except services.PosError as exc:
            _raise(exc)
        rows = services.find(request.query_params.get("q") or "", loc)
        return Response(PosItemSerializer(rows, many=True).data)


def _quote_out(q: dict[str, Any]) -> dict[str, Any]:
    return {
        **{k: q[k] for k in ("lines", "subtotal", "discount_total", "total", "coupon")},
        "customer_email": q["customer"].email if q["customer"] else "",
    }


class PosQuoteView(_Pos):
    @extend_schema(request=PosQuoteInSerializer, responses={200: PosQuoteSerializer})
    def post(self, request: Request) -> Response:
        PosQuoteInSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            q = services.quote(_body(request))
        except services.PosError as exc:
            _raise(exc)
        return Response(PosQuoteSerializer(_quote_out(q)).data)


class PosSaleView(_Pos):
    @extend_schema(request=PosSaleInSerializer, responses={201: PosSaleSerializer})
    def post(self, request: Request) -> Response:
        PosSaleInSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            order, change = services.sell(request.user, _body(request))
        except services.PosError as exc:
            _raise(exc)
        return Response(
            PosSaleSerializer(
                {
                    "id": order.pk,
                    "number": order.number,
                    "total": order.total,
                    "payment_method": order.payment_method,
                    "change_due": change,
                    "location": order.location.name if order.location else "",
                    "created_at": order.created_at,
                }
            ).data,
            status=201,
        )


class PosRecentView(_Pos):
    permission = "pos.sale.view"

    @extend_schema(responses={200: PosSaleSerializer(many=True)})
    def get(self, request: Request) -> Response:
        rows = [
            {
                "id": o.pk,
                "number": o.number,
                "total": o.total,
                "payment_method": o.payment_method,
                "change_due": None,
                "location": o.location.name if o.location else "",
                "created_at": o.created_at,
            }
            for o in services.recent_sales()
        ]
        return Response(PosSaleSerializer(rows, many=True).data)


class PosReceiptView(_Pos):
    permission = "pos.sale.view"

    @extend_schema(
        parameters=[OpenApiParameter("change", OpenApiTypes.STR, required=False)],
        responses={(200, "application/pdf"): OpenApiTypes.BINARY},
    )
    def get(self, request: Request, order_id: str) -> HttpResponse:
        order = (
            Order.objects.filter(pk=order_id, channel=Order.Channel.POS)
            .prefetch_related("lines")
            .first()
        )
        if order is None:
            raise ApiError("Sale not found.", "not_found", 404)
        try:
            change = services._money(request.query_params.get("change"), "change")
        except services.PosError:
            change = None
        resp = HttpResponse(
            receipt_pdf(order, request.user.tenant.name, change),
            content_type="application/pdf",
        )
        resp["Content-Disposition"] = f'inline; filename="receipt-{order.number}.pdf"'
        return resp
