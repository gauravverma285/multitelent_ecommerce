"""AI assistant API (/api/v1/admin/ai). Answers 404 while the module is off."""

from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import TenantAdminAPIView
from apps.ai import services
from apps.catalog.models import Product
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError
from core.middleware.request_id import get_request_id


class AiStatusSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()
    configured = serializers.BooleanField()
    daily_limit = serializers.IntegerField()
    used_today = serializers.IntegerField()


class ProductCopyRequestSerializer(serializers.Serializer):
    product = serializers.UUIDField()


class ProductCopySerializer(serializers.Serializer):
    description = serializers.CharField()
    seo_title = serializers.CharField()
    seo_description = serializers.CharField()


class _Ai(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("catalog.product.edit")()]


class AiStatusView(_Ai):
    @extend_schema(responses={200: AiStatusSerializer})
    def get(self, request: Request) -> Response:
        return Response(AiStatusSerializer(services.status()).data)


class ProductCopyView(_Ai):
    @extend_schema(request=ProductCopyRequestSerializer, responses={200: ProductCopySerializer})
    def post(self, request: Request) -> Response:
        data = ProductCopyRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        product = (
            Product.objects.select_related("primary_category")
            .prefetch_related("variants")
            .filter(pk=data.validated_data["product"])
            .first()
        )
        if product is None:
            raise ApiError("Product not found.", "not_found", 404)
        try:
            out = services.product_copy(request.user, product)
        except services.AiError as exc:
            # Returned, not raised: raising would roll back the request transaction, and with it
            # the usage counter of a call that was made (and paid for) but failed or declined.
            return Response(
                {
                    "type": f"urn:problem:{exc.code}",
                    "code": exc.code,
                    "detail": exc.detail,
                    "fields": {},
                    "request_id": get_request_id(),
                },
                status=exc.status,
            )
        return Response(ProductCopySerializer(out).data)
