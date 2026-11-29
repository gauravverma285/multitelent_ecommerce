"""Platform API: settings, announcements, analytics overview."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, ClassVar

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import (
    CrossTenantMixin,
    IsRealmPrincipal,
    PlatformAPIView,
    PlatformViewSet,
)
from apps.accounts.models import User
from apps.audit import services as audit
from apps.platform_ops import services
from apps.platform_ops.models import Announcement
from apps.platform_ops.settings_registry import SETTINGS
from apps.rbac.permissions import HasPermission
from apps.subscriptions.models import CURRENT_STATUSES, Plan, Subscription
from apps.support.models import Ticket
from apps.tenancy.models import Tenant


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
class SettingItemSerializer(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()
    description = serializers.CharField()
    kind = serializers.CharField()
    value = serializers.JSONField()


def _settings_payload() -> list[dict[str, Any]]:
    values = services.all_settings()
    return [
        {
            "key": k,
            "label": d.label,
            "description": d.description,
            "kind": d.kind,
            "value": values[k],
        }
        for k, d in SETTINGS.items()
    ]


class SettingsView(PlatformAPIView):
    permission_classes: ClassVar[list] = [
        IsRealmPrincipal,
        HasPermission("platform.setting.manage_settings"),
    ]

    @extend_schema(responses={200: SettingItemSerializer(many=True)})
    def get(self, request: Request) -> Response:
        return Response(_settings_payload())

    @extend_schema(
        request={"application/json": {"type": "object", "additionalProperties": True}},
        responses={200: SettingItemSerializer(many=True)},
    )
    def patch(self, request: Request) -> Response:
        if not isinstance(request.data, dict):
            raise serializers.ValidationError({"non_field_errors": ["Send an object of settings."]})
        try:
            services.update_settings(dict(request.data), actor=request.user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        return Response(_settings_payload())


# ---------------------------------------------------------------------------
# Announcements
# ---------------------------------------------------------------------------
class AnnouncementSerializer(serializers.ModelSerializer):
    plans = serializers.SlugRelatedField(
        many=True, slug_field="code", queryset=Plan.objects.all(), required=False
    )

    class Meta:
        model = Announcement
        fields = [
            "id",
            "title",
            "body",
            "severity",
            "audience",
            "plans",
            "starts_at",
            "ends_at",
            "is_published",
            "published_at",
            "created_at",
        ]
        read_only_fields = ["id", "is_published", "published_at", "created_at"]

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        starts = attrs.get("starts_at", getattr(self.instance, "starts_at", None))
        ends = attrs.get("ends_at", getattr(self.instance, "ends_at", None))
        if starts and ends and ends <= starts:
            raise serializers.ValidationError({"ends_at": ["Must be after the start time."]})
        audience = attrs.get(
            "audience", getattr(self.instance, "audience", Announcement.Audience.ALL)
        )
        plans = attrs.get("plans")
        if plans is None and self.instance is not None:
            plans = list(self.instance.plans.all())
        if audience == Announcement.Audience.PLANS and not plans:
            raise serializers.ValidationError({"plans": ["Choose at least one plan."]})
        return attrs


class AnnouncementViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    PlatformViewSet,
):
    serializer_class = AnnouncementSerializer
    queryset = Announcement.objects.prefetch_related("plans").order_by("-created_at")
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "platform.announcement.view",
        "retrieve": "platform.announcement.view",
        "create": "platform.announcement.create",
        "update": "platform.announcement.edit",
        "partial_update": "platform.announcement.edit",
        "destroy": "platform.announcement.delete",
        "publish": "platform.announcement.publish",
        "unpublish": "platform.announcement.publish",
    }

    def perform_create(self, serializer: Any) -> None:
        obj = serializer.save(created_by_id=self.request.user.pk)
        audit.record("platform.announcement_created", actor=self.request.user, target=obj)

    def perform_update(self, serializer: Any) -> None:
        obj = serializer.save()
        audit.record("platform.announcement_updated", actor=self.request.user, target=obj)

    def perform_destroy(self, instance: Announcement) -> None:
        audit.record("platform.announcement_deleted", actor=self.request.user, target=instance)
        instance.delete()

    @extend_schema(request=None, responses={200: AnnouncementSerializer})
    @action(detail=True, methods=["post"])
    def publish(self, request: Request, pk: str | None = None) -> Response:
        obj = self.get_object()
        obj.is_published = True
        obj.published_at = obj.published_at or timezone.now()
        obj.save(update_fields=["is_published", "published_at", "updated_at"])
        audit.record("platform.announcement_published", actor=request.user, target=obj)
        return Response(AnnouncementSerializer(obj).data)

    @extend_schema(request=None, responses={200: AnnouncementSerializer})
    @action(detail=True, methods=["post"])
    def unpublish(self, request: Request, pk: str | None = None) -> Response:
        obj = self.get_object()
        obj.is_published = False
        obj.save(update_fields=["is_published", "updated_at"])
        audit.record("platform.announcement_unpublished", actor=request.user, target=obj)
        return Response(AnnouncementSerializer(obj).data)


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------
class CountItemSerializer(serializers.Serializer):
    key = serializers.CharField()
    count = serializers.IntegerField()


class DailyPointSerializer(serializers.Serializer):
    date = serializers.DateField()
    count = serializers.IntegerField()


class OverviewSerializer(serializers.Serializer):
    tenants_total = serializers.IntegerField()
    tenants_by_status = CountItemSerializer(many=True)
    tenants_created_last_30_days = DailyPointSerializer(many=True)
    users_by_type = CountItemSerializer(many=True)
    subscriptions_by_plan = CountItemSerializer(many=True)
    monthly_recurring_revenue_minor = serializers.DictField(child=serializers.IntegerField())
    open_support_tickets = serializers.IntegerField()


class AnalyticsViewSet(CrossTenantMixin, PlatformViewSet):
    action_permissions: ClassVar[dict[str, str]] = {"overview": "platform.analytics.view"}

    @extend_schema(responses={200: OverviewSerializer})
    @action(detail=False, methods=["get"])
    def overview(self, request: Request) -> Response:
        since = timezone.now() - timedelta(days=30)
        by_status = Tenant.objects.values("status").annotate(count=Count("id")).order_by("status")
        created = (
            Tenant.objects.filter(created_at__gte=since)
            .annotate(date=TruncDate("created_at"))
            .values("date")
            .annotate(count=Count("id"))
            .order_by("date")
        )
        users = (
            User.objects.values("principal_type")
            .annotate(count=Count("id"))
            .order_by("principal_type")
        )
        current = Subscription.objects.filter(status__in=CURRENT_STATUSES)
        by_plan = current.values("plan__code").annotate(count=Count("id")).order_by("plan__code")
        mrr: dict[str, int] = {}
        for row in (
            current.filter(status=Subscription.Status.ACTIVE)
            .values("plan__currency", "plan__interval")
            .annotate(total=Sum("plan__price_minor"))
        ):
            monthly = row["total"] if row["plan__interval"] == "month" else row["total"] // 12
            mrr[row["plan__currency"]] = mrr.get(row["plan__currency"], 0) + monthly
        return Response(
            {
                "tenants_total": Tenant.objects.count(),
                "tenants_by_status": [{"key": r["status"], "count": r["count"]} for r in by_status],
                "tenants_created_last_30_days": [
                    {"date": r["date"], "count": r["count"]} for r in created
                ],
                "users_by_type": [{"key": r["principal_type"], "count": r["count"]} for r in users],
                "subscriptions_by_plan": [
                    {"key": r["plan__code"], "count": r["count"]} for r in by_plan
                ],
                "monthly_recurring_revenue_minor": mrr,
                "open_support_tickets": Ticket.objects.filter(
                    status__in=[Ticket.Status.OPEN, Ticket.Status.PENDING]
                ).count(),
            },
            status=status.HTTP_200_OK,
        )
