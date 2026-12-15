"""Store analytics API (/api/v1/admin/analytics)."""

from __future__ import annotations

import csv
import io

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import TenantAdminAPIView
from apps.analytics import services
from apps.rbac.permissions import HasPermission

MONEY = {"max_digits": 14, "decimal_places": 2}
RANGE_PARAMS = [
    OpenApiParameter("from", OpenApiTypes.DATE, description="Start date (store timezone)"),
    OpenApiParameter("to", OpenApiTypes.DATE, description="End date, inclusive"),
    OpenApiParameter("interval", OpenApiTypes.STR, enum=["day", "week", "month"]),
]


class SummarySerializer(serializers.Serializer):
    orders = serializers.IntegerField()
    units = serializers.IntegerField()
    gross = serializers.DecimalField(**MONEY)
    discounts = serializers.DecimalField(**MONEY)
    shipping = serializers.DecimalField(**MONEY)
    net = serializers.DecimalField(**MONEY)
    refunds = serializers.DecimalField(**MONEY)
    tax = serializers.DecimalField(**MONEY)
    average_order_value = serializers.DecimalField(**MONEY)
    customers_new = serializers.IntegerField()
    customers_returning = serializers.IntegerField()
    guest_or_walk_in_orders = serializers.IntegerField()


class SeriesPointSerializer(serializers.Serializer):
    period = serializers.DateField()
    orders = serializers.IntegerField()
    net = serializers.DecimalField(**MONEY)
    discounts = serializers.DecimalField(**MONEY)
    refunds = serializers.DecimalField(**MONEY)


class TopProductSerializer(serializers.Serializer):
    product_name = serializers.CharField()
    units = serializers.IntegerField()
    sales = serializers.DecimalField(**MONEY)


class TopCategorySerializer(serializers.Serializer):
    category = serializers.CharField()
    units = serializers.IntegerField()
    sales = serializers.DecimalField(**MONEY)


class ChannelSerializer(serializers.Serializer):
    channel = serializers.CharField()
    orders = serializers.IntegerField()
    net = serializers.DecimalField(**MONEY)


class PaymentMethodSerializer(serializers.Serializer):
    payment_method = serializers.CharField()
    orders = serializers.IntegerField()
    net = serializers.DecimalField(**MONEY)


class CouponPerformanceSerializer(serializers.Serializer):
    name = serializers.CharField()
    orders = serializers.IntegerField()
    discount = serializers.DecimalField(**MONEY)
    sales = serializers.DecimalField(**MONEY)


class GstRowSerializer(serializers.Serializer):
    rate = serializers.DecimalField(max_digits=5, decimal_places=2)
    supply = serializers.ChoiceField(choices=["intra", "inter"])
    taxable = serializers.DecimalField(**MONEY)
    cgst = serializers.DecimalField(**MONEY)
    sgst = serializers.DecimalField(**MONEY)
    igst = serializers.DecimalField(**MONEY)
    tax = serializers.DecimalField(**MONEY)


class SalesReportSerializer(serializers.Serializer):
    # "from" is a keyword in Python: declared below.
    to = serializers.DateField()
    timezone = serializers.CharField()
    interval = serializers.CharField()
    summary = SummarySerializer()
    series = SeriesPointSerializer(many=True)
    top_products = TopProductSerializer(many=True)
    top_categories = TopCategorySerializer(many=True)
    channels = ChannelSerializer(many=True)
    payment_methods = PaymentMethodSerializer(many=True)
    coupons = CouponPerformanceSerializer(many=True)
    gst = GstRowSerializer(many=True)


SalesReportSerializer._declared_fields["from"] = serializers.DateField()


def _range(request: Request) -> tuple[services.Range, str]:
    try:
        r = services.parse_range(request.query_params.get("from"), request.query_params.get("to"))
    except services.AnalyticsError as exc:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    interval = request.query_params.get("interval") or "day"
    if interval not in ("day", "week", "month"):
        raise serializers.ValidationError({"interval": ["Use day, week or month."]})
    return r, interval


class SalesReportView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("analytics.report.view")()]

    @extend_schema(parameters=RANGE_PARAMS, responses={200: SalesReportSerializer})
    def get(self, request: Request) -> Response:
        r, interval = _range(request)
        return Response(SalesReportSerializer(services.report(r, interval)).data)


class ReportExportView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("analytics.report.export")()]

    @extend_schema(
        parameters=[
            *RANGE_PARAMS,
            OpenApiParameter("report", OpenApiTypes.STR, enum=list(services.EXPORTS)),
        ],
        responses={(200, "text/csv"): OpenApiTypes.STR},
    )
    def get(self, request: Request) -> HttpResponse:
        r, interval = _range(request)
        kind = request.query_params.get("report") or "series"
        if kind not in services.EXPORTS:
            raise serializers.ValidationError({"report": ["Unknown report."]})
        cols, rows = services.export_rows(kind, r, interval)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(cols)
        for row in rows:
            w.writerow([services.safe_cell(v) for v in row])
        resp = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="{kind}-{r.start}-{r.end}.csv"'
        return resp
