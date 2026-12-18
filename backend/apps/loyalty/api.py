"""Loyalty points API: store admin settings, balances and adjustments; the customer's points."""

from __future__ import annotations

from typing import Any, ClassVar

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import permissions, serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import StoreAPIView, TenantAdminAPIView
from apps.accounts.models import PrincipalType, User
from apps.loyalty import services
from apps.loyalty.models import LoyaltyAccount, PointsEntry
from apps.modules.permissions import RequiresModule
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError
from core.tenant_context import require_tenant_id


def _raise(exc: services.LoyaltyError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


def _body(request: Request) -> dict[str, Any]:
    return request.data if isinstance(request.data, dict) else {}


class LoyaltySettingsSerializer(serializers.Serializer):
    points_per_100 = serializers.DecimalField(max_digits=6, decimal_places=2)
    first_order_bonus = serializers.IntegerField()
    signup_bonus = serializers.IntegerField()
    point_value = serializers.DecimalField(max_digits=6, decimal_places=2)
    min_redeem_points = serializers.IntegerField()
    max_redeem_percent = serializers.IntegerField()
    expiry_months = serializers.IntegerField()


class LoyaltySettingsWriteSerializer(serializers.Serializer):
    points_per_100 = serializers.DecimalField(max_digits=8, decimal_places=2, required=False)
    first_order_bonus = serializers.IntegerField(required=False)
    signup_bonus = serializers.IntegerField(required=False)
    point_value = serializers.DecimalField(max_digits=8, decimal_places=2, required=False)
    min_redeem_points = serializers.IntegerField(required=False)
    max_redeem_percent = serializers.IntegerField(required=False)
    expiry_months = serializers.IntegerField(required=False)


class PointsEntrySerializer(serializers.ModelSerializer):
    kind_label = serializers.CharField(source="get_kind_display")
    status_label = serializers.CharField(source="get_status_display")
    order_number = serializers.SerializerMethodField()

    class Meta:
        model = PointsEntry
        fields = (
            "id",
            "kind",
            "kind_label",
            "status",
            "status_label",
            "points",
            "order_number",
            "note",
            "available_at",
            "expires_at",
            "remaining",
            "created_at",
        )

    def get_order_number(self, obj: PointsEntry) -> str:
        return obj.order.number if obj.order_id and obj.order else ""


class PointsSummarySerializer(serializers.Serializer):
    balance = serializers.IntegerField()
    pending = serializers.IntegerField()
    value = serializers.DecimalField(
        max_digits=12, decimal_places=2, help_text="What the balance is worth now, in rupees."
    )
    next_expiry_points = serializers.IntegerField()
    next_expiry_at = serializers.DateTimeField(allow_null=True)


def _summary(customer: User) -> dict[str, Any]:
    s = services.summary(customer)
    return {
        "balance": s.balance,
        "pending": s.pending,
        "value": s.value,
        "next_expiry_points": s.next_expiry_points,
        "next_expiry_at": s.next_expiry_at,
    }


class LoyaltyAccountRowSerializer(serializers.ModelSerializer):
    customer_id = serializers.UUIDField(source="customer.id")
    email = serializers.EmailField(source="customer.email")
    name = serializers.SerializerMethodField()

    class Meta:
        model = LoyaltyAccount
        fields = ("customer_id", "email", "name", "balance", "pending", "updated_at")

    def get_name(self, obj: LoyaltyAccount) -> str:
        return f"{obj.customer.first_name} {obj.customer.last_name}".strip()


class LoyaltyAccountsSerializer(serializers.Serializer):
    total_balance = serializers.IntegerField()
    total_pending = serializers.IntegerField()
    results = LoyaltyAccountRowSerializer(many=True)


class LoyaltyCustomerSerializer(serializers.Serializer):
    customer_id = serializers.UUIDField()
    email = serializers.EmailField()
    name = serializers.CharField()
    summary = PointsSummarySerializer()
    entries = PointsEntrySerializer(many=True)


class AdjustSerializer(serializers.Serializer):
    points = serializers.IntegerField(help_text="Positive to add, negative to remove.")
    note = serializers.CharField(max_length=200)


class CustomerSearchRowSerializer(serializers.Serializer):
    customer_id = serializers.UUIDField()
    email = serializers.EmailField()
    name = serializers.CharField()


class _Admin(TenantAdminAPIView):
    permission: ClassVar[str] = ""

    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [
            *super().get_permissions(),
            RequiresModule("loyalty")(),
            HasPermission(self.permission)(),
        ]


def _customer(pk: Any) -> User:
    try:
        return User.objects.get(
            pk=pk, tenant_id=require_tenant_id(), principal_type=PrincipalType.CUSTOMER
        )
    except (User.DoesNotExist, ValueError, TypeError) as exc:
        raise ApiError("Customer not found.", "not_found", 404) from exc


def _customer_data(customer: User) -> dict[str, Any]:
    return {
        "customer_id": customer.pk,
        "email": customer.email,
        "name": f"{customer.first_name} {customer.last_name}".strip(),
        "summary": _summary(customer),
        "entries": list(services.history(customer)),
    }


class LoyaltySettingsView(_Admin):
    permission = "loyalty.settings.manage_settings"

    @extend_schema(responses={200: LoyaltySettingsSerializer})
    def get(self, request: Request) -> Response:
        return Response(
            LoyaltySettingsSerializer(services.public_settings(services.get_settings())).data
        )

    @extend_schema(
        request=LoyaltySettingsWriteSerializer, responses={200: LoyaltySettingsSerializer}
    )
    def patch(self, request: Request) -> Response:
        try:
            s = services.update_settings(request.user, dict(_body(request)))
        except services.LoyaltyError as exc:
            _raise(exc)
        return Response(LoyaltySettingsSerializer(services.public_settings(s)).data)


class LoyaltyAccountsView(_Admin):
    """Customers with points, highest balance first (at most 100)."""

    permission = "loyalty.points.view"

    @extend_schema(
        parameters=[OpenApiParameter("search", str, required=False)],
        responses={200: LoyaltyAccountsSerializer},
    )
    def get(self, request: Request) -> Response:
        totals = services.totals()
        rows = services.accounts(request.query_params.get("search", "")[:100])[:100]
        return Response(
            LoyaltyAccountsSerializer(
                {
                    "total_balance": totals["balance"],
                    "total_pending": totals["pending"],
                    "results": rows,
                }
            ).data
        )


class LoyaltyCustomerSearchView(_Admin):
    """Find any customer by email, name or phone (to see or adjust points)."""

    permission = "loyalty.points.view"

    @extend_schema(
        parameters=[OpenApiParameter("q", str, required=True)],
        responses={200: CustomerSearchRowSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        from django.db.models import Q

        term = request.query_params.get("q", "").strip()[:100]
        if len(term) < 2:
            return Response([])
        qs = User.objects.filter(
            tenant_id=require_tenant_id(), principal_type=PrincipalType.CUSTOMER
        ).filter(
            Q(email__icontains=term)
            | Q(first_name__icontains=term)
            | Q(last_name__icontains=term)
            | Q(phone__icontains=term)
        )[:20]
        return Response(
            CustomerSearchRowSerializer(
                [
                    {
                        "customer_id": u.pk,
                        "email": u.email,
                        "name": f"{u.first_name} {u.last_name}".strip(),
                    }
                    for u in qs
                ],
                many=True,
            ).data
        )


class LoyaltyCustomerView(_Admin):
    permission = "loyalty.points.view"

    @extend_schema(responses={200: LoyaltyCustomerSerializer})
    def get(self, request: Request, customer_id: str) -> Response:
        return Response(LoyaltyCustomerSerializer(_customer_data(_customer(customer_id))).data)


class LoyaltyAdjustView(_Admin):
    permission = "loyalty.points.edit"

    @extend_schema(request=AdjustSerializer, responses={200: LoyaltyCustomerSerializer})
    def post(self, request: Request, customer_id: str) -> Response:
        customer = _customer(customer_id)
        body = _body(request)
        try:
            services.adjust(request.user, customer, body.get("points"), body.get("note"))
        except services.LoyaltyError as exc:
            _raise(exc)
        return Response(LoyaltyCustomerSerializer(_customer_data(customer)).data)


class StoreLoyaltySerializer(serializers.Serializer):
    enabled = serializers.BooleanField()
    program = LoyaltySettingsSerializer(allow_null=True)
    account = PointsSummarySerializer(allow_null=True)
    entries = PointsEntrySerializer(many=True)


class StoreLoyaltyView(StoreAPIView):
    """The store's points programme (for "earn N points" hints) and, when signed in, the
    customer's points and history."""

    permission_classes: ClassVar[list] = [permissions.AllowAny]

    @extend_schema(responses={200: StoreLoyaltySerializer})
    def get(self, request: Request) -> Response:
        if not services.enabled():
            return Response(
                StoreLoyaltySerializer(
                    {"enabled": False, "program": None, "account": None, "entries": []}
                ).data
            )
        user = request.user
        signed_in = bool(
            user
            and user.is_authenticated
            and getattr(user, "principal_type", None) == PrincipalType.CUSTOMER
        )
        return Response(
            StoreLoyaltySerializer(
                {
                    "enabled": True,
                    "program": services.public_settings(services.get_settings()),
                    "account": _summary(user) if signed_in else None,
                    "entries": list(services.history(user, 50)) if signed_in else [],
                }
            ).data
        )
