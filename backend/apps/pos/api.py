"""Point of sale API (/api/v1/admin/pos). Every endpoint answers 404 while the module is off."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import TenantAdminAPIView
from apps.orders.documents import receipt_pdf
from apps.orders.models import Order
from apps.pos import services, shifts
from apps.pos.models import Shift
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


class ShiftSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    location = serializers.UUIDField(source="location_id")
    location_name = serializers.CharField(source="location.name")
    register = serializers.CharField()
    status = serializers.CharField()
    opening_float = serializers.DecimalField(max_digits=12, decimal_places=2)
    opened_at = serializers.DateTimeField()
    closed_at = serializers.DateTimeField(allow_null=True)
    expected_cash = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    counted_cash = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)


class PosContextSerializer(serializers.Serializer):
    locations = PosLocationSerializer(many=True)
    payment_methods = serializers.ListField(child=serializers.CharField())
    require_shift = serializers.BooleanField(help_text="Sales need an open shift.")
    open_shifts = ShiftSummarySerializer(many=True)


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
    shift = serializers.UUIDField(required=False, allow_null=True)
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
                    "require_shift": shifts.settings_for_tenant().require_shift,
                    "open_shifts": Shift.objects.filter(status=Shift.Status.OPEN)
                    .select_related("location")
                    .order_by("location__name", "register"),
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


# ---------------------------------------------------------------------------
# Shifts, refunds at the till, receipts (Phase 12)
# ---------------------------------------------------------------------------
class TenderTotalSerializer(serializers.Serializer):
    method = serializers.CharField()
    label = serializers.CharField()
    sales = serializers.DecimalField(max_digits=12, decimal_places=2)
    refunds = serializers.DecimalField(max_digits=12, decimal_places=2)
    net = serializers.DecimalField(max_digits=12, decimal_places=2)


class CashMovementSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    kind = serializers.CharField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    reason = serializers.CharField()
    reason_label = serializers.CharField(source="get_reason_display")
    note = serializers.CharField()
    created_at = serializers.DateTimeField()


class ShiftReportSerializer(serializers.Serializer):
    sale_count = serializers.IntegerField()
    tenders = TenderTotalSerializer(many=True)
    cash_sales = serializers.DecimalField(max_digits=12, decimal_places=2)
    cash_refunds = serializers.DecimalField(max_digits=12, decimal_places=2)
    cash_in = serializers.DecimalField(max_digits=12, decimal_places=2)
    cash_out = serializers.DecimalField(max_digits=12, decimal_places=2)
    expected_cash = serializers.DecimalField(max_digits=12, decimal_places=2)
    counted_cash = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    variance = serializers.DecimalField(
        max_digits=12, decimal_places=2, allow_null=True, help_text="Counted minus expected."
    )


class ShiftSerializer(ShiftSummarySerializer):
    note = serializers.CharField()
    cash_movements = CashMovementSerializer(many=True)
    report = serializers.SerializerMethodField()

    @extend_schema_field(ShiftReportSerializer)
    def get_report(self, obj: Shift) -> dict[str, Any]:
        return ShiftReportSerializer(shifts.report(obj)).data


class ShiftOpenSerializer(serializers.Serializer):
    location = serializers.UUIDField()
    register = serializers.CharField(required=False, allow_blank=True)
    opening_float = serializers.CharField()


class CashMovementInSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["in", "out"])
    amount = serializers.CharField()
    reason = serializers.ChoiceField(
        choices=["bank_deposit", "petty_cash", "float_top_up", "other"]
    )
    note = serializers.CharField(required=False, allow_blank=True)


class ShiftCloseSerializer(serializers.Serializer):
    counted_cash = serializers.CharField()
    note = serializers.CharField(required=False, allow_blank=True)


class PosSettingsSerializer(serializers.Serializer):
    require_shift = serializers.BooleanField()


def _shift_out(shift: Shift) -> dict[str, Any]:
    shift = Shift.objects.select_related("location").get(pk=shift.pk)
    return ShiftSerializer(shift).data


class PosSettingsView(_Pos):
    permission = "pos.settings.manage_settings"

    @extend_schema(responses={200: PosSettingsSerializer})
    def get(self, request: Request) -> Response:
        return Response(PosSettingsSerializer(shifts.settings_for_tenant()).data)

    @extend_schema(request=PosSettingsSerializer, responses={200: PosSettingsSerializer})
    def patch(self, request: Request) -> Response:
        PosSettingsSerializer(data=request.data, partial=True).is_valid(raise_exception=True)
        return Response(
            PosSettingsSerializer(shifts.update_settings(request.user, _body(request))).data
        )


class ShiftListView(_Pos):
    permission = "pos.sale.view"

    def get_permissions(self):  # type: ignore[no-untyped-def]
        if self.request.method == "POST":
            self.permission = "pos.shift.create"
        return super().get_permissions()

    @extend_schema(
        parameters=[OpenApiParameter("status", OpenApiTypes.STR)],
        responses={200: ShiftSummarySerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        qs = Shift.objects.select_related("location")
        st = request.query_params.get("status")
        if st in Shift.Status.values:
            qs = qs.filter(status=st)
        return Response(ShiftSummarySerializer(qs[:100], many=True).data)

    @extend_schema(request=ShiftOpenSerializer, responses={201: ShiftSerializer})
    def post(self, request: Request) -> Response:
        ShiftOpenSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            shift = shifts.open_shift(request.user, _body(request))
        except services.PosError as exc:
            _raise(exc)
        return Response(_shift_out(shift), status=201)


def _get_shift(shift_id: Any) -> Shift:
    shift = Shift.objects.filter(pk=shift_id).first()
    if shift is None:
        raise ApiError("Shift not found.", "not_found", 404)
    return shift


class ShiftDetailView(_Pos):
    permission = "pos.sale.view"

    @extend_schema(responses={200: ShiftSerializer})
    def get(self, request: Request, shift_id: str) -> Response:
        return Response(_shift_out(_get_shift(shift_id)))


class ShiftCashView(_Pos):
    permission = "pos.shift.create"

    @extend_schema(request=CashMovementInSerializer, responses={201: ShiftSerializer})
    def post(self, request: Request, shift_id: str) -> Response:
        CashMovementInSerializer(data=request.data).is_valid(raise_exception=True)
        shift = _get_shift(shift_id)
        try:
            shifts.cash_movement(request.user, shift, _body(request))
        except services.PosError as exc:
            _raise(exc)
        return Response(_shift_out(shift), status=201)


class ShiftCloseView(_Pos):
    permission = "pos.shift.create"

    @extend_schema(request=ShiftCloseSerializer, responses={200: ShiftSerializer})
    def post(self, request: Request, shift_id: str) -> Response:
        ShiftCloseSerializer(data=request.data).is_valid(raise_exception=True)
        shift = _get_shift(shift_id)
        try:
            shifts.close_shift(request.user, shift, _body(request))
        except services.PosError as exc:
            _raise(exc)
        return Response(_shift_out(shift))


class TillLineSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    product_name = serializers.CharField()
    variant_label = serializers.CharField()
    sku = serializers.CharField()
    quantity = serializers.IntegerField()
    returned_quantity = serializers.IntegerField()
    net_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    refundable_quantity = serializers.IntegerField()


class TillSaleSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    invoice_number = serializers.CharField()
    status = serializers.CharField()
    payment_method = serializers.CharField()
    total = serializers.DecimalField(max_digits=12, decimal_places=2)
    refunded_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    location = serializers.CharField()
    created_at = serializers.DateTimeField()
    lines = TillLineSerializer(many=True)


def _till_sale(order: Order) -> dict[str, Any]:
    allowed = shifts.returnable(order)
    return TillSaleSerializer(
        {
            "id": order.pk,
            "number": order.number,
            "invoice_number": order.invoice_number,
            "status": order.status,
            "payment_method": order.payment_method,
            "total": order.total,
            "refunded_total": order.refunded_total,
            "location": order.location.name if order.location else "",
            "created_at": order.created_at,
            "lines": [
                {
                    "id": ln.pk,
                    "product_name": ln.product_name,
                    "variant_label": ln.variant_label,
                    "sku": ln.sku,
                    "quantity": ln.quantity,
                    "returned_quantity": ln.returned_quantity,
                    "net_total": ln.net_total,
                    "refundable_quantity": max(0, allowed.get(str(ln.pk), 0)),
                }
                for ln in order.lines.all()
            ],
        }
    ).data


class TillFindView(_Pos):
    permission = "pos.refund.create"

    @extend_schema(
        parameters=[OpenApiParameter("q", OpenApiTypes.STR, description="Order or receipt number")],
        responses={200: TillSaleSerializer},
    )
    def get(self, request: Request) -> Response:
        order = shifts.find_sale(request.query_params.get("q") or "")
        if order is None:
            raise ApiError("No in-store sale with this number.", "not_found", 404)
        return Response(_till_sale(order))


class TillRefundInSerializer(serializers.Serializer):
    lines = serializers.DictField(
        child=serializers.IntegerField(), help_text="{order line id: quantity}"
    )
    restock = serializers.BooleanField(required=False, default=True)
    shift = serializers.UUIDField(required=False, allow_null=True)
    reason = serializers.ChoiceField(
        choices=sorted(
            ["damaged", "wrong_item", "not_as_described", "size_fit", "changed_mind", "other"]
        ),
        required=False,
    )


class TillRefundSerializer(serializers.Serializer):
    sale = TillSaleSerializer()
    return_number = serializers.CharField()
    refund_amount = serializers.DecimalField(max_digits=12, decimal_places=2)


class TillRefundView(_Pos):
    permission = "pos.refund.create"

    @extend_schema(request=TillRefundInSerializer, responses={201: TillRefundSerializer})
    def post(self, request: Request, order_id: str) -> Response:
        TillRefundInSerializer(data=request.data).is_valid(raise_exception=True)
        order = Order.objects.filter(pk=order_id, channel=Order.Channel.POS).first()
        if order is None:
            raise ApiError("Sale not found.", "not_found", 404)
        try:
            rr = shifts.till_refund(request.user, order, _body(request))
        except services.PosError as exc:
            _raise(exc)
        order.refresh_from_db()
        return Response(
            TillRefundSerializer(
                {
                    "sale": _till_sale(order),
                    "return_number": rr.number,
                    "refund_amount": rr.refund_amount,
                }
            ).data,
            status=201,
        )


class PosReceiptLineSerializer(serializers.Serializer):
    name = serializers.CharField()
    label = serializers.CharField()
    quantity = serializers.IntegerField()
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2)
    line_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    discount = serializers.DecimalField(max_digits=12, decimal_places=2)
    gst_rate = serializers.DecimalField(max_digits=5, decimal_places=2, allow_null=True)


class PosReceiptPaymentSerializer(serializers.Serializer):
    label = serializers.CharField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)


class PosReceiptSerializer(serializers.Serializer):
    store_name = serializers.CharField()
    address = serializers.ListField(child=serializers.CharField())
    gstin = serializers.CharField()
    number = serializers.CharField()
    invoice_number = serializers.CharField()
    created_at = serializers.DateTimeField()
    location = serializers.CharField()
    register = serializers.CharField()
    lines = PosReceiptLineSerializer(many=True)
    subtotal = serializers.DecimalField(max_digits=12, decimal_places=2)
    discount_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    coupon_code = serializers.CharField()
    tax_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    cgst = serializers.DecimalField(max_digits=12, decimal_places=2)
    sgst = serializers.DecimalField(max_digits=12, decimal_places=2)
    igst = serializers.DecimalField(max_digits=12, decimal_places=2)
    total = serializers.DecimalField(max_digits=12, decimal_places=2)
    currency = serializers.CharField()
    payments = PosReceiptPaymentSerializer(many=True)
    change_due = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    refunded_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    order_url = serializers.CharField(allow_null=True)
    qr_svg = serializers.CharField(allow_null=True)


class ReceiptDataView(_Pos):
    permission = "pos.sale.view"

    @extend_schema(
        parameters=[OpenApiParameter("change", OpenApiTypes.STR, required=False)],
        responses={200: PosReceiptSerializer},
    )
    def get(self, request: Request, order_id: str) -> Response:
        order = (
            Order.objects.filter(pk=order_id, channel=Order.Channel.POS)
            .select_related("location", "pos_shift")
            .prefetch_related("lines", "payments")
            .first()
        )
        if order is None:
            raise ApiError("Sale not found.", "not_found", 404)
        try:
            change = services._money(request.query_params.get("change"), "change")
        except services.PosError:
            change = None
        lines = list(order.lines.all())
        addr = order.shipping_address or {}
        url = shifts.order_link(order)
        return Response(
            PosReceiptSerializer(
                {
                    "store_name": request.user.tenant.name,
                    "address": [
                        x
                        for x in (
                            addr.get("line1", ""),
                            " ".join(
                                str(addr.get(k) or "") for k in ("city", "state", "postal_code")
                            ).strip(),
                            addr.get("phone", ""),
                        )
                        if x
                    ],
                    "gstin": order.seller_gstin,
                    "number": order.number,
                    "invoice_number": order.invoice_number,
                    "created_at": order.created_at,
                    "location": order.location.name if order.location else "",
                    "register": order.pos_shift.register if order.pos_shift else "",
                    "lines": [
                        {
                            "name": ln.product_name,
                            "label": ln.variant_label,
                            "quantity": ln.quantity,
                            "unit_price": ln.unit_price,
                            "line_total": ln.line_total,
                            "discount": ln.discount_amount,
                            "gst_rate": ln.gst_rate,
                        }
                        for ln in lines
                    ],
                    "subtotal": order.subtotal,
                    "discount_total": order.discount_total,
                    "coupon_code": order.coupon_code,
                    "tax_total": order.tax_total,
                    "cgst": sum((ln.cgst for ln in lines), Decimal("0")),
                    "sgst": sum((ln.sgst for ln in lines), Decimal("0")),
                    "igst": sum((ln.igst for ln in lines), Decimal("0")),
                    "total": order.total,
                    "currency": order.currency,
                    "payments": [
                        {"label": p.get_method_display(), "amount": p.amount}
                        for p in order.payments.all()
                    ],
                    "change_due": change,
                    "refunded_total": order.refunded_total,
                    "order_url": url,
                    "qr_svg": shifts.qr_svg(url) if url else None,
                }
            ).data
        )
