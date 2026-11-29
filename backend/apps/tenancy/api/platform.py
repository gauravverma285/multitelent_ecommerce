"""Platform (Super Admin) API for tenants, domains, subscriptions and usage."""

from __future__ import annotations

from typing import Any, ClassVar

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import mixins, serializers, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import CrossTenantMixin, PlatformViewSet
from apps.subscriptions.models import Plan
from apps.subscriptions.services import (
    SubscriptionError,
    assign_plan,
    cancel_subscription,
    current_subscription,
    tenant_usage,
)
from apps.tenancy import domains as domain_service
from apps.tenancy.models import Tenant, TenantDomain
from apps.tenancy.services import create_tenant, set_tenant_status
from core.api.exceptions import ApiError
from core.api.pagination import SmallPagePagination


def _as_drf(exc: DjangoValidationError) -> serializers.ValidationError:
    return serializers.ValidationError(
        exc.message_dict if hasattr(exc, "error_dict") else {"non_field_errors": exc.messages}
    )


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------
class DnsRecordSerializer(serializers.Serializer):
    type = serializers.CharField()
    name = serializers.CharField()
    value = serializers.CharField()


class DomainSerializer(serializers.ModelSerializer):
    verification_record = serializers.SerializerMethodField()

    class Meta:
        model = TenantDomain
        fields = [
            "id",
            "domain",
            "kind",
            "is_primary",
            "verification_status",
            "verified_at",
            "last_checked_at",
            "verification_record",
            "created_at",
        ]
        read_only_fields = fields

    @extend_schema_field(DnsRecordSerializer(allow_null=True))
    def get_verification_record(self, obj: TenantDomain) -> dict[str, str] | None:
        record = domain_service.verification_record(obj)
        if record is None:
            return None
        return {"type": record.type, "name": record.name, "value": record.value}


class DomainCreateSerializer(serializers.Serializer):
    domain = serializers.CharField(max_length=253)


class SubscriptionSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    plan_code = serializers.CharField(source="plan.code")
    plan_name = serializers.CharField(source="plan.name")
    status = serializers.CharField()
    trial_ends_at = serializers.DateTimeField(allow_null=True)
    current_period_start = serializers.DateTimeField()
    current_period_end = serializers.DateTimeField()
    cancel_at_period_end = serializers.BooleanField()


class TenantSerializer(serializers.ModelSerializer):
    primary_domain = serializers.SerializerMethodField()
    subscription = serializers.SerializerMethodField()

    class Meta:
        model = Tenant
        fields = [
            "id",
            "slug",
            "name",
            "status",
            "default_currency",
            "default_locale",
            "timezone",
            "activated_at",
            "suspended_at",
            "created_at",
            "primary_domain",
            "subscription",
        ]
        read_only_fields = ["id", "slug", "status", "activated_at", "suspended_at", "created_at"]

    def get_primary_domain(self, obj: Tenant) -> str | None:
        primary = next((d for d in obj.domains.all() if d.is_primary), None)
        return primary.domain if primary else None

    @extend_schema_field(SubscriptionSummarySerializer(allow_null=True))
    def get_subscription(self, obj: Tenant) -> dict[str, Any] | None:
        sub = current_subscription(obj)
        return dict(SubscriptionSummarySerializer(sub).data) if sub else None


class TenantCreateSerializer(serializers.Serializer):
    slug = serializers.CharField(max_length=63)
    name = serializers.CharField(max_length=200)
    owner_email = serializers.EmailField(max_length=254)
    owner_first_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    owner_last_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    plan_code = serializers.SlugField(max_length=50, required=False, allow_blank=True)
    activate = serializers.BooleanField(default=True)


class TenantUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tenant
        fields = ["name", "default_currency", "default_locale", "timezone"]

    def validate_default_currency(self, value: str) -> str:
        if len(value) != 3 or not value.isalpha() or not value.isupper():
            raise serializers.ValidationError("Use a 3-letter ISO 4217 code, e.g. INR.")
        return value

    def validate_timezone(self, value: str) -> str:
        from zoneinfo import available_timezones

        if value not in available_timezones():
            raise serializers.ValidationError("Unknown time zone.")
        return value


class TenantStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=[Tenant.Status.ACTIVE, Tenant.Status.SUSPENDED, Tenant.Status.DEACTIVATED]
    )
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class AssignPlanSerializer(serializers.Serializer):
    plan_code = serializers.SlugField(max_length=50)
    with_trial = serializers.BooleanField(default=True)


class CancelSubscriptionSerializer(serializers.Serializer):
    at_period_end = serializers.BooleanField(default=True)


class UsageLineSerializer(serializers.Serializer):
    resource = serializers.CharField()
    used = serializers.IntegerField()
    limit = serializers.IntegerField(allow_null=True)
    exceeded = serializers.BooleanField()


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------
class TenantViewSet(
    CrossTenantMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    PlatformViewSet,
):
    serializer_class = TenantSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "platform.tenant.view",
        "retrieve": "platform.tenant.view",
        "create": "platform.tenant.create",
        "partial_update": "platform.tenant.edit",
        "set_status": "platform.tenant.manage_settings",
        "domains": "platform.tenant.view",
        "add_domain": "platform.tenant.edit",
        "verify_domain": "platform.tenant.edit",
        "make_primary": "platform.tenant.edit",
        "remove_domain": "platform.tenant.edit",
        "usage": "platform.tenant.view",
        "subscription": "platform.subscription.view",
        "assign_plan": "platform.subscription.edit",
        "cancel_subscription": "platform.subscription.edit",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        qs = Tenant.objects.prefetch_related("domains").order_by("-created_at")
        params = self.request.query_params
        if q := params.get("q", "").strip():
            qs = qs.filter(
                Q(slug__icontains=q) | Q(name__icontains=q) | Q(domains__domain__icontains=q)
            ).distinct()
        if st := params.get("status"):
            qs = qs.filter(status=st)
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter("q", str, description="Search slug, name or domain"),
            OpenApiParameter("status", str, enum=Tenant.Status.values),
        ]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=TenantCreateSerializer, responses={201: TenantSerializer})
    def create(self, request: Request) -> Response:
        data = TenantCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        try:
            result = create_tenant(
                slug=v["slug"],
                name=v["name"],
                owner_email=v["owner_email"],
                owner_first_name=v.get("owner_first_name", ""),
                owner_last_name=v.get("owner_last_name", ""),
                activate=v["activate"],
                plan_code=v.get("plan_code") or None,
                actor=request.user,
            )
        except DjangoValidationError as exc:
            raise _as_drf(exc) from exc
        return Response(TenantSerializer(result.tenant).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=TenantUpdateSerializer, responses={200: TenantSerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        tenant = self.get_object()
        data = TenantUpdateSerializer(tenant, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.save()
        from apps.audit import services as audit

        audit.record(
            "platform.tenant_updated",
            actor=request.user,
            target=tenant,
            changes=data.validated_data,
        )
        return Response(TenantSerializer(tenant).data)

    @extend_schema(request=TenantStatusSerializer, responses={200: TenantSerializer})
    @action(detail=True, methods=["post"], url_path="status")
    def set_status(self, request: Request, pk: str | None = None) -> Response:
        tenant = self.get_object()
        data = TenantStatusSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        set_tenant_status(
            tenant,
            data.validated_data["status"],
            reason=data.validated_data.get("reason", ""),
            actor=request.user,
        )
        return Response(TenantSerializer(tenant).data)

    # --- domains ------------------------------------------------------------
    @extend_schema(responses={200: DomainSerializer(many=True)})
    @action(detail=True, methods=["get"], pagination_class=None)
    def domains(self, request: Request, pk: str | None = None) -> Response:
        tenant = self.get_object()
        items = TenantDomain.objects.filter(tenant=tenant).order_by("-is_primary", "domain")
        return Response(DomainSerializer(items, many=True).data)

    @extend_schema(request=DomainCreateSerializer, responses={201: DomainSerializer})
    @domains.mapping.post
    def add_domain(self, request: Request, pk: str | None = None) -> Response:
        tenant = self.get_object()
        data = DomainCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            obj = domain_service.add_custom_domain(
                tenant, data.validated_data["domain"], actor=request.user
            )
        except DjangoValidationError as exc:
            raise _as_drf(exc) from exc
        return Response(DomainSerializer(obj).data, status=status.HTTP_201_CREATED)

    def _domain(self, tenant: Tenant, domain_id: str) -> TenantDomain:
        return get_object_or_404(TenantDomain, pk=domain_id, tenant=tenant)

    @extend_schema(request=None, responses={200: DomainSerializer})
    @action(detail=True, methods=["post"], url_path=r"domains/(?P<domain_id>[0-9a-f-]{36})/verify")
    def verify_domain(
        self, request: Request, pk: str | None = None, domain_id: str = ""
    ) -> Response:
        obj = self._domain(self.get_object(), domain_id)
        domain_service.verify_domain(obj, actor=request.user)
        return Response(DomainSerializer(obj).data)

    @extend_schema(request=None, responses={200: DomainSerializer})
    @action(
        detail=True, methods=["post"], url_path=r"domains/(?P<domain_id>[0-9a-f-]{36})/make-primary"
    )
    def make_primary(
        self, request: Request, pk: str | None = None, domain_id: str = ""
    ) -> Response:
        obj = self._domain(self.get_object(), domain_id)
        try:
            domain_service.make_primary(obj, actor=request.user)
        except DjangoValidationError as exc:
            raise _as_drf(exc) from exc
        return Response(DomainSerializer(obj).data)

    @extend_schema(request=None, responses={204: None})
    @action(detail=True, methods=["delete"], url_path=r"domains/(?P<domain_id>[0-9a-f-]{36})")
    def remove_domain(
        self, request: Request, pk: str | None = None, domain_id: str = ""
    ) -> Response:
        obj = self._domain(self.get_object(), domain_id)
        try:
            domain_service.remove_domain(obj, actor=request.user)
        except DjangoValidationError as exc:
            raise _as_drf(exc) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)

    # --- usage & subscription ----------------------------------------------
    @extend_schema(responses={200: UsageLineSerializer(many=True)})
    @action(detail=True, methods=["get"], pagination_class=None)
    def usage(self, request: Request, pk: str | None = None) -> Response:
        lines = tenant_usage(self.get_object())
        return Response(
            [
                {"resource": u.resource, "used": u.used, "limit": u.limit, "exceeded": u.exceeded}
                for u in lines
            ]
        )

    @extend_schema(responses={200: SubscriptionSummarySerializer})
    @action(detail=True, methods=["get"])
    def subscription(self, request: Request, pk: str | None = None) -> Response:
        sub = current_subscription(self.get_object())
        if sub is None:
            raise ApiError("This tenant has no subscription.", "no_subscription", 404)
        return Response(SubscriptionSummarySerializer(sub).data)

    @extend_schema(request=AssignPlanSerializer, responses={200: SubscriptionSummarySerializer})
    @subscription.mapping.post
    def assign_plan(self, request: Request, pk: str | None = None) -> Response:
        tenant = self.get_object()
        data = AssignPlanSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        plan = Plan.objects.filter(code=data.validated_data["plan_code"]).first()
        if plan is None:
            raise serializers.ValidationError({"plan_code": ["Unknown plan."]})
        try:
            sub = assign_plan(
                tenant, plan, with_trial=data.validated_data["with_trial"], actor=request.user
            )
        except SubscriptionError as exc:
            raise ApiError(str(exc), "plan_unavailable", 400) from exc
        return Response(SubscriptionSummarySerializer(sub).data)

    @extend_schema(
        request=CancelSubscriptionSerializer, responses={200: SubscriptionSummarySerializer}
    )
    @action(detail=True, methods=["post"], url_path="subscription/cancel")
    def cancel_subscription(self, request: Request, pk: str | None = None) -> Response:
        data = CancelSubscriptionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            sub = cancel_subscription(
                self.get_object(),
                at_period_end=data.validated_data["at_period_end"],
                actor=request.user,
            )
        except SubscriptionError as exc:
            raise ApiError(str(exc), "no_subscription", 404) from exc
        return Response(SubscriptionSummarySerializer(sub).data)
