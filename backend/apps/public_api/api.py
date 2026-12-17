"""The store's public API (/api/public/v1) and API key management (/api/v1/admin/api-keys).

Public endpoints are the admin endpoints with API-key authentication instead of a staff
session: the same services, validation and data scoping run, as the key's creator, and each
action also needs the key to carry its scope. Money never moves through this API: no refunds,
cancellations or payments.
"""

from __future__ import annotations

from typing import Any, ClassVar

from django.db.models import Count, Q
from drf_spectacular.utils import extend_schema
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework import mixins, serializers
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import TenantAdminAPIView, TenantAdminModelViewSet
from apps.accounts.models import PrincipalType, User
from apps.catalog.api import ProductViewSet
from apps.inventory.api import StockViewSet
from apps.orders.api import AdminOrderViewSet
from apps.public_api import services
from apps.public_api.authentication import ApiKeyAuthentication, ApiKeyRateThrottle, HasScope
from apps.public_api.models import ApiKey
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError
from core.api.pagination import SmallPagePagination


def _raise(exc: services.ApiKeyError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


class _Public:
    """Mixed in before an admin viewset."""

    authentication_classes: ClassVar[list] = [ApiKeyAuthentication]
    throttle_classes: ClassVar[list] = [ApiKeyRateThrottle]
    required_scopes: ClassVar[dict[str, str]] = {}

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        try:
            services.require_enabled()
        except services.ApiKeyError as exc:
            _raise(exc)
        super().initial(request, *args, **kwargs)  # type: ignore[misc]

    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasScope()]  # type: ignore[misc]


class PublicProductViewSet(_Public, ProductViewSet):
    required_scopes: ClassVar[dict[str, str]] = {
        "list": "catalog:read",
        "retrieve": "catalog:read",
        "create": "catalog:write",
        "update": "catalog:write",
    }


class PublicStockViewSet(_Public, StockViewSet):
    required_scopes: ClassVar[dict[str, str]] = {
        "list": "inventory:read",
        "retrieve": "inventory:read",
        "adjust": "inventory:write",
    }


class PublicStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=[
            ("processing", "Processing"),
            ("packed", "Packed"),
            ("out_for_delivery", "Out for delivery"),
            ("delivered", "Delivered"),
        ],
        help_text="Cancelling and refunding are not available through the API.",
    )
    note = serializers.CharField(required=False, allow_blank=True)


class PublicOrderViewSet(_Public, AdminOrderViewSet):
    required_scopes: ClassVar[dict[str, str]] = {
        "list": "orders:read",
        "retrieve": "orders:read",
        "set_status": "orders:write",
        "ship": "orders:write",
        "shipment_status": "orders:write",
    }

    @extend_schema(request=PublicStatusSerializer)
    def set_status(self, request: Request, pk: str | None = None) -> Response:
        # Cancelling moves money (refunds): only fulfilment statuses are allowed here.
        PublicStatusSerializer(data=request.data).is_valid(raise_exception=True)
        return super().set_status(request, pk)


class PublicCustomerSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    first_name = serializers.CharField()
    last_name = serializers.CharField()
    phone = serializers.CharField()
    status = serializers.CharField()
    order_count = serializers.IntegerField()
    created_at = serializers.DateTimeField()


class PublicCustomerViewSet(
    _Public, mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet
):
    pagination_class = SmallPagePagination
    serializer_class = PublicCustomerSerializer
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "customers.customer.view",
        "retrieve": "customers.customer.view",
    }
    required_scopes: ClassVar[dict[str, str]] = {
        "list": "customers:read",
        "retrieve": "customers:read",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        qs = User.objects.filter(principal_type=PrincipalType.CUSTOMER).annotate(
            order_count=Count("orders", distinct=True)
        )
        q = (self.request.query_params.get("q") or "").strip()[:100]
        if q:
            qs = qs.filter(Q(email__icontains=q) | Q(phone__icontains=q))
        return qs.order_by("-created_at")


# ---------------------------------------------------------------------------
# Docs (on the store's domain, only while the module is on)
# ---------------------------------------------------------------------------
class _DocsGate:
    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [AllowAny]

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        if getattr(request._request, "tenant", None) is None:
            raise ApiError("Not found.", "not_found", 404)
        try:
            services.require_enabled()
        except services.ApiKeyError as exc:
            _raise(exc)
        super().initial(request, *args, **kwargs)  # type: ignore[misc]


class PublicSchemaView(_DocsGate, SpectacularAPIView):
    pass


class PublicDocsView(_DocsGate, SpectacularSwaggerView):
    pass


# ---------------------------------------------------------------------------
# Store admin: API keys
# ---------------------------------------------------------------------------
class ApiScopeSerializer(serializers.Serializer):
    scope = serializers.CharField()
    description = serializers.CharField()
    allowed = serializers.BooleanField(help_text="You hold the permission this scope needs.")


class ApiKeySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    prefix = serializers.CharField()
    scopes = serializers.ListField(child=serializers.CharField())
    status = serializers.ChoiceField(
        choices=[("active", "Active"), ("expired", "Expired"), ("revoked", "Revoked")]
    )
    created_by = serializers.CharField(source="created_by.email")
    created_at = serializers.DateTimeField()
    last_used_at = serializers.DateTimeField(allow_null=True)
    expires_at = serializers.DateTimeField(allow_null=True)
    revoked_at = serializers.DateTimeField(allow_null=True)


class ApiKeyCreatedSerializer(ApiKeySerializer):
    key = serializers.CharField(help_text="Shown only now.")


class ApiKeyWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    scopes = serializers.ListField(child=serializers.CharField())
    expires_in_days = serializers.IntegerField(required=False, allow_null=True)


def _key_out(key: ApiKey) -> dict[str, Any]:
    key.status = services.key_status(key)  # type: ignore[attr-defined]
    return ApiKeySerializer(key).data


class _Keys(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission(services.PERMISSION)()]

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        try:
            services.require_enabled()
        except services.ApiKeyError as exc:
            _raise(exc)


class ApiScopesView(_Keys):
    @extend_schema(responses={200: ApiScopeSerializer(many=True)})
    def get(self, request: Request) -> Response:
        from apps.rbac.selectors import has_permission

        return Response(
            [
                {"scope": s, "description": d, "allowed": has_permission(request.user, perm)}
                for s, (d, perm) in services.SCOPES.items()
            ]
        )


class ApiKeysView(_Keys):
    @extend_schema(responses={200: ApiKeySerializer(many=True)})
    def get(self, request: Request) -> Response:
        keys = ApiKey.objects.select_related("created_by").order_by("-created_at")
        return Response([_key_out(k) for k in keys])

    @extend_schema(request=ApiKeyWriteSerializer, responses={201: ApiKeyCreatedSerializer})
    def post(self, request: Request) -> Response:
        if not isinstance(request.data, dict):
            raise serializers.ValidationError({"non_field_errors": ["Expected an object."]})
        try:
            key, full = services.create_key(request.user, dict(request.data))
        except services.ApiKeyError as exc:
            _raise(exc)
        return Response({**_key_out(key), "key": full}, status=201)


class ApiKeyRevokeView(_Keys):
    @extend_schema(request=None, responses={200: ApiKeySerializer})
    def post(self, request: Request, key_id: Any) -> Response:
        try:
            key = services.revoke_key(request.user, services.get_key(key_id))
        except services.ApiKeyError as exc:
            _raise(exc)
        return Response(_key_out(services.get_key(key.pk)))
