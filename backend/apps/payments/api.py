"""Razorpay settlement reconciliation (admin): report, fetch now, CSV export, settings."""

from __future__ import annotations

from datetime import date
from typing import Any

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import TenantAdminAPIView
from apps.payments import recon
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError

MONEY = {"max_digits": 14, "decimal_places": 2}


class SettlementRowSerializer(serializers.Serializer):
    settlement_id = serializers.CharField()
    utr = serializers.CharField()
    settled_at = serializers.DateTimeField(allow_null=True)
    items = serializers.IntegerField()
    gross = serializers.DecimalField(**MONEY)
    refunds = serializers.DecimalField(**MONEY)
    fees = serializers.DecimalField(**MONEY)
    tax = serializers.DecimalField(**MONEY)
    net = serializers.DecimalField(**MONEY)


class UnsettledRowSerializer(serializers.Serializer):
    payment_id = serializers.CharField()
    order_number = serializers.CharField()
    amount = serializers.DecimalField(**MONEY)
    paid_at = serializers.DateTimeField(allow_null=True)
    days = serializers.IntegerField()


class UnmatchedRowSerializer(serializers.Serializer):
    entity_id = serializers.CharField()
    type = serializers.CharField()
    amount = serializers.DecimalField(**MONEY)
    settlement_id = serializers.CharField()
    settled_at = serializers.DateTimeField(allow_null=True)
    order_id = serializers.CharField()


class MonthlyFeeSerializer(serializers.Serializer):
    month = serializers.CharField()
    items = serializers.IntegerField()
    gross = serializers.DecimalField(**MONEY)
    fees = serializers.DecimalField(**MONEY)
    tax = serializers.DecimalField(**MONEY)


class SettlementReportSerializer(serializers.Serializer):
    settlements = SettlementRowSerializer(many=True)
    unsettled = UnsettledRowSerializer(many=True)
    unmatched = UnmatchedRowSerializer(many=True)
    monthly_fees = MonthlyFeeSerializer(many=True)
    unsettled_days = serializers.IntegerField()
    last_run_at = serializers.DateTimeField(allow_null=True)
    last_error = serializers.CharField()


class FetchRequestSerializer(serializers.Serializer):
    start = serializers.DateField()
    end = serializers.DateField()


class FetchResultSerializer(serializers.Serializer):
    items = serializers.IntegerField()
    days = serializers.IntegerField()


class ReconSettingsSerializer(serializers.Serializer):
    unsettled_days = serializers.IntegerField(min_value=1, max_value=30)


def _raise(exc: recon.ReconError) -> None:
    raise ApiError(exc.detail, exc.code, exc.status) from exc


def _dates(request: Request) -> tuple[date | None, date | None]:
    out: list[date | None] = []
    for key in ("start", "end"):
        raw = request.query_params.get(key)
        try:
            out.append(date.fromisoformat(raw) if raw else None)
        except ValueError as exc:
            raise ApiError(f"Use YYYY-MM-DD for {key}.", "invalid", 400) from exc
    return out[0], out[1]


DATE_PARAMS = [
    OpenApiParameter("start", OpenApiTypes.DATE),
    OpenApiParameter("end", OpenApiTypes.DATE),
]


class _View(TenantAdminAPIView):
    permission = "payments.settlement.view"

    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission(self.permission)()]


class SettlementReportView(_View):
    @extend_schema(parameters=DATE_PARAMS, responses={200: SettlementReportSerializer})
    def get(self, request: Request) -> Response:
        start, end = _dates(request)
        return Response(SettlementReportSerializer(recon.report(start, end)).data)


class SettlementExportView(_View):
    @extend_schema(
        parameters=[
            OpenApiParameter("kind", str, enum=list(recon.CSV_COLUMNS), required=True),
            *DATE_PARAMS,
        ],
        responses={(200, "text/csv"): OpenApiTypes.STR},
    )
    def get(self, request: Request) -> HttpResponse:
        start, end = _dates(request)
        kind = request.query_params.get("kind", "")
        try:
            body = recon.to_csv(kind, start, end)
        except recon.ReconError as exc:
            _raise(exc)
        resp = HttpResponse(body, content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="razorpay-{kind}.csv"'
        return resp


class SettlementFetchView(_View):
    permission = "payments.settings.manage_settings"

    @extend_schema(request=FetchRequestSerializer, responses={200: FetchResultSerializer})
    def post(self, request: Request) -> Response:
        data = FetchRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            result = recon.fetch_now(
                request.user, data.validated_data["start"], data.validated_data["end"]
            )
        except recon.ReconError as exc:
            # Answered without raising, so the error noted on the settings is kept (a raised
            # error rolls the request's transaction back).
            return Response(
                {
                    "type": f"urn:problem:{exc.code}",
                    "code": exc.code,
                    "detail": exc.detail,
                    "fields": {},
                },
                status=exc.status,
            )
        return Response(FetchResultSerializer(result).data)


class ReconSettingsView(_View):
    permission = "payments.settings.manage_settings"

    @extend_schema(request=ReconSettingsSerializer, responses={200: ReconSettingsSerializer})
    def patch(self, request: Request) -> Response:
        data = ReconSettingsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        days: Any = data.validated_data["unsettled_days"]
        try:
            recon.update_unsettled_days(request.user, days)
        except recon.ReconError as exc:
            _raise(exc)
        return Response({"unsettled_days": days})
