"""Store admin: GST settings and the list of products that cannot be sold without a GST rate."""

from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import TenantAdminAPIView
from apps.catalog.models import Product
from apps.rbac.permissions import HasPermission
from apps.tax import services
from core.api.exceptions import ApiError


def _raise(exc: services.TaxError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


class TaxSettingsSerializer(serializers.Serializer):
    gst_enabled = serializers.BooleanField()
    gstin = serializers.CharField(allow_blank=True)
    legal_name = serializers.CharField(allow_blank=True)
    address = serializers.CharField(allow_blank=True)
    state_code = serializers.CharField(allow_blank=True)
    state_name = serializers.CharField(allow_blank=True)
    shipping_gst_rate = serializers.DecimalField(max_digits=5, decimal_places=2)
    invoice_prefix = serializers.CharField()
    allowed_rates = serializers.ListField(child=serializers.CharField())


class TaxSettingsWriteSerializer(serializers.Serializer):
    gst_enabled = serializers.BooleanField(required=False)
    gstin = serializers.CharField(required=False, allow_blank=True, max_length=20)
    legal_name = serializers.CharField(required=False, allow_blank=True, max_length=200)
    address = serializers.CharField(required=False, allow_blank=True, max_length=500)
    shipping_gst_rate = serializers.DecimalField(max_digits=5, decimal_places=2, required=False)
    invoice_prefix = serializers.CharField(required=False, allow_blank=True, max_length=10)


def _payload(s: Any) -> dict[str, Any]:
    return TaxSettingsSerializer(services.public_settings(s)).data


class TaxSettingsView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("tax.settings.manage_settings")()]

    @extend_schema(responses={200: TaxSettingsSerializer})
    def get(self, request: Request) -> Response:
        return Response(_payload(services.settings_for_tenant()))

    @extend_schema(request=TaxSettingsWriteSerializer, responses={200: TaxSettingsSerializer})
    def patch(self, request: Request) -> Response:
        data = TaxSettingsWriteSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        try:
            s = services.update_settings(request.user, dict(data.validated_data))
        except services.TaxError as exc:
            _raise(exc)
        return Response(_payload(s))


class MissingTaxProductSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    status = serializers.CharField()
    primary_category_name = serializers.CharField(allow_null=True)


class MissingTaxDataView(TenantAdminAPIView):
    """Active and draft products with no GST rate (their own or a category's). At most 200."""

    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("catalog.product.view")()]

    @extend_schema(responses={200: MissingTaxProductSerializer(many=True)})
    def get(self, request: Request) -> Response:
        products = list(
            Product.objects.exclude(status=Product.Status.ARCHIVED)
            .filter(gst_rate__isnull=True)
            .select_related("primary_category")
            .order_by("name")
        )
        rates = services.rates_for(products)
        missing = [p for p in products if rates[p.pk].rate is None][:200]
        return Response(
            MissingTaxProductSerializer(
                [
                    {
                        "id": p.pk,
                        "name": p.name,
                        "status": p.status,
                        "primary_category_name": p.primary_category.name
                        if p.primary_category_id
                        else None,
                    }
                    for p in missing
                ],
                many=True,
            ).data
        )
