"""Platform API: subscription plans and the module catalog."""

from __future__ import annotations

from typing import Any, ClassVar

from django.db.models import Count, Q
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import CrossTenantMixin, PlatformViewSet
from apps.audit import services as audit
from apps.modules.models import Module
from apps.subscriptions.models import CURRENT_STATUSES, Plan
from core.api.exceptions import ApiError


class ModuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Module
        fields = ["code", "name", "description", "is_core", "default_enabled", "is_active"]
        read_only_fields = fields


class PlanSerializer(serializers.ModelSerializer):
    modules = serializers.SlugRelatedField(
        many=True, slug_field="code", queryset=Module.objects.filter(is_active=True), required=False
    )
    active_subscriptions = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Plan
        fields = [
            "id",
            "code",
            "name",
            "description",
            "price_minor",
            "currency",
            "interval",
            "trial_days",
            "max_staff",
            "max_products",
            "max_storage_mb",
            "modules",
            "is_active",
            "is_public",
            "sort_order",
            "active_subscriptions",
            "created_at",
        ]
        read_only_fields = ["id", "created_at", "active_subscriptions"]

    def validate_currency(self, value: str) -> str:
        if len(value) != 3 or not value.isalpha() or not value.isupper():
            raise serializers.ValidationError("Use a 3-letter ISO 4217 code, e.g. INR.")
        return value

    def validate_modules(self, value: list[Module]) -> list[Module]:
        # Core modules are always included; listing them is redundant but harmless.
        return [m for m in value if not m.is_core]


class PlanViewSet(
    CrossTenantMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    PlatformViewSet,
):
    serializer_class = PlanSerializer
    pagination_class = None
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "platform.plan.view",
        "retrieve": "platform.plan.view",
        "create": "platform.plan.create",
        "partial_update": "platform.plan.edit",
        "update": "platform.plan.edit",
        "destroy": "platform.plan.delete",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return Plan.objects.prefetch_related("modules").annotate(
            active_subscriptions=Count(
                "subscriptions", filter=Q(subscriptions__status__in=CURRENT_STATUSES)
            )
        )

    def perform_create(self, serializer: Any) -> None:
        plan = serializer.save()
        audit.record(
            "platform.plan_created",
            actor=self.request.user,
            target=plan,
            changes={"code": plan.code},
        )

    def perform_update(self, serializer: Any) -> None:
        plan = serializer.save()
        audit.record(
            "platform.plan_updated",
            actor=self.request.user,
            target=plan,
            changes={k: str(v) for k, v in serializer.validated_data.items()},
        )

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        plan = self.get_object()
        if plan.subscriptions.exists():
            raise ApiError(
                "Plans with subscriptions cannot be deleted; deactivate it instead.",
                "plan_in_use",
                status.HTTP_409_CONFLICT,
            )
        audit.record(
            "platform.plan_deleted", actor=request.user, target=plan, changes={"code": plan.code}
        )
        plan.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ModuleCatalogViewSet(mixins.ListModelMixin, PlatformViewSet):
    serializer_class = ModuleSerializer
    pagination_class = None
    action_permissions: ClassVar[dict[str, str]] = {"list": "platform.module.view"}

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return Module.objects.order_by("-is_core", "code")
