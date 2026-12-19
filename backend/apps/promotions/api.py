"""Store admin API for coupons, automatic promotions and marketing settings (/api/v1/admin)."""

from __future__ import annotations

from typing import Any, ClassVar

from drf_spectacular.utils import extend_schema
from rest_framework import mixins, permissions, serializers, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import StoreAPIView, TenantAdminAPIView, TenantAdminModelViewSet
from apps.promotions import services
from apps.promotions.models import Coupon, CouponRedemption
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError
from core.api.pagination import SmallPagePagination


def _raise(exc: services.PromotionError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


class CouponSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()
    discount_given = serializers.SerializerMethodField()
    customer_emails = serializers.SerializerMethodField()

    class Meta:
        model = Coupon
        fields = [
            "id",
            "code",
            "name",
            "description",
            "kind",
            "value",
            "buy_quantity",
            "get_quantity",
            "applies_to",
            "category_ids",
            "product_ids",
            "seller_ids",
            "customer_ids",
            "customer_emails",
            "first_order_only",
            "min_subtotal",
            "max_discount",
            "usage_limit",
            "per_customer_limit",
            "times_used",
            "starts_at",
            "ends_at",
            "auto_apply",
            "show_badge",
            "is_active",
            "status",
            "discount_given",
            "created_at",
        ]

    def get_status(self, obj: Coupon) -> str:
        from django.utils import timezone

        now = timezone.now()
        if not obj.is_active:
            return "paused"
        if obj.ends_at and obj.ends_at <= now:
            return "expired"
        if obj.starts_at and obj.starts_at > now:
            return "scheduled"
        if obj.usage_limit is not None and obj.times_used >= obj.usage_limit:
            return "used_up"
        return "active"

    def get_customer_emails(self, obj: Coupon) -> list[str]:
        if not obj.customer_ids:
            return []
        from apps.accounts.models import User

        return sorted(User.objects.filter(pk__in=obj.customer_ids).values_list("email", flat=True))

    def get_discount_given(self, obj: Coupon) -> str:
        total = getattr(obj, "discount_sum", None)
        return f"{total or 0:.2f}"


class CouponWriteSerializer(serializers.Serializer):
    """Documentation of the write body; validation happens in ``services.save_coupon``."""

    code = serializers.CharField(required=False, allow_blank=True)
    name = serializers.CharField()
    description = serializers.CharField(required=False, allow_blank=True)
    kind = serializers.ChoiceField(choices=Coupon.Kind.choices)
    value = serializers.CharField(required=False)
    buy_quantity = serializers.IntegerField(required=False, allow_null=True)
    get_quantity = serializers.IntegerField(required=False, allow_null=True)
    applies_to = serializers.ChoiceField(choices=Coupon.AppliesTo.choices, required=False)
    category_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    product_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    seller_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    customer_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    customer_emails = serializers.ListField(
        child=serializers.CharField(), required=False, help_text="Instead of customer_ids."
    )
    first_order_only = serializers.BooleanField(required=False)
    min_subtotal = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    max_discount = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    usage_limit = serializers.IntegerField(required=False, allow_null=True)
    per_customer_limit = serializers.IntegerField(required=False, allow_null=True)
    starts_at = serializers.DateTimeField(required=False, allow_null=True)
    ends_at = serializers.DateTimeField(required=False, allow_null=True)
    auto_apply = serializers.BooleanField(required=False)
    show_badge = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)


class RedemptionSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.number")
    order_id = serializers.UUIDField(source="order.id")
    customer_email = serializers.CharField(source="order.email")

    class Meta:
        model = CouponRedemption
        fields = [
            "id",
            "order_id",
            "order_number",
            "customer_email",
            "discount",
            "shipping_discount",
            "created_at",
        ]


def _body(request: Request) -> dict[str, Any]:
    if not isinstance(request.data, dict):
        raise serializers.ValidationError({"non_field_errors": ["Expected an object."]})
    return dict(request.data)


class CouponViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    TenantAdminModelViewSet,
):
    serializer_class = CouponSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "marketing.coupon.view",
        "retrieve": "marketing.coupon.view",
        "redemptions": "marketing.coupon.view",
        "create": "marketing.coupon.create",
        "partial_update": "marketing.coupon.edit",
        "destroy": "marketing.coupon.delete",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        from django.db.models import Q, Sum

        qs = Coupon.objects.annotate(discount_sum=Sum("redemptions__discount")).order_by(
            "-created_at"
        )
        q = (self.request.query_params.get("q") or "").strip()[:60]
        if q:
            qs = qs.filter(Q(code__icontains=q) | Q(name__icontains=q))
        kind = self.request.query_params.get("type")
        if kind == "automatic":
            qs = qs.filter(code="")
        elif kind == "code":
            qs = qs.exclude(code="")
        return qs

    @extend_schema(request=CouponWriteSerializer, responses={201: CouponSerializer})
    def create(self, request: Request) -> Response:
        try:
            c = services.save_coupon(request.user, None, _body(request))
        except services.PromotionError as exc:
            _raise(exc)
        return Response(CouponSerializer(self.get_queryset().get(pk=c.pk)).data, status=201)

    @extend_schema(request=CouponWriteSerializer, responses={200: CouponSerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        try:
            c = services.save_coupon(request.user, self.get_object(), _body(request))
        except services.PromotionError as exc:
            _raise(exc)
        return Response(CouponSerializer(self.get_queryset().get(pk=c.pk)).data)

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        try:
            services.delete_coupon(request.user, self.get_object())
        except services.PromotionError as exc:
            _raise(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(responses={200: RedemptionSerializer(many=True)})
    @action(detail=True, methods=["get"], pagination_class=None)
    def redemptions(self, request: Request, pk: str | None = None) -> Response:
        rows = (
            CouponRedemption.objects.filter(coupon=self.get_object())
            .select_related("order")
            .order_by("-created_at")[:200]
        )
        return Response(RedemptionSerializer(rows, many=True).data)


class MarketingSettingsSerializer(serializers.Serializer):
    abandoned_cart_enabled = serializers.BooleanField()
    abandoned_cart_hours = serializers.IntegerField(min_value=1, max_value=72)


class MarketingSettingsView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("marketing.settings.manage_settings")()]

    @extend_schema(responses={200: MarketingSettingsSerializer})
    def get(self, request: Request) -> Response:
        return Response(MarketingSettingsSerializer(services.settings_for_tenant()).data)

    @extend_schema(
        request=MarketingSettingsSerializer(partial=True),
        responses={200: MarketingSettingsSerializer},
    )
    def patch(self, request: Request) -> Response:
        data = MarketingSettingsSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        s = services.settings_for_tenant()
        for k, v in data.validated_data.items():
            setattr(s, k, v)
        s.save()
        from apps.audit import services as audit

        audit.record(
            "marketing.settings_updated", actor=request.user, target=s, changes=data.validated_data
        )
        return Response(MarketingSettingsSerializer(s).data)


# ---------------------------------------------------------------------------
# Storefront (public)
# ---------------------------------------------------------------------------
class UnsubscribeSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=500)


class UnsubscribeView(StoreAPIView):
    """Opt out of cart reminders from the emailed link (POST from the storefront page, so mail
    scanners that prefetch links cannot unsubscribe people)."""

    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]

    @extend_schema(request=UnsubscribeSerializer, responses={204: None})
    def post(self, request: Request) -> Response:
        data = UnsubscribeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if not services.unsubscribe(data.validated_data["token"], request._request):
            raise ApiError("This link is not valid.", "invalid_token", 400)
        return Response(status=status.HTTP_204_NO_CONTENT)
