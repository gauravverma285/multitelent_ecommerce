"""Tenant-admin API: own plan & limits, modules, announcements."""

from __future__ import annotations

from typing import Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import IsRealmPrincipal, TenantAdminAPIView
from apps.audit import services as audit
from apps.modules.models import Module
from apps.modules.services import ModuleNotEntitled, enabled_module_codes, set_module_enabled
from apps.platform_ops.models import Announcement
from apps.platform_ops.services import active_announcements_for
from apps.rbac.permissions import HasPermission
from apps.subscriptions.services import current_subscription, entitled_module_codes, tenant_usage
from core.api.exceptions import ApiError


class PlanLimitSerializer(serializers.Serializer):
    resource = serializers.CharField()
    used = serializers.IntegerField()
    limit = serializers.IntegerField(allow_null=True)
    exceeded = serializers.BooleanField()


class MySubscriptionSerializer(serializers.Serializer):
    plan_code = serializers.CharField(allow_null=True)
    plan_name = serializers.CharField(allow_null=True)
    status = serializers.CharField(allow_null=True)
    trial_ends_at = serializers.DateTimeField(allow_null=True)
    current_period_end = serializers.DateTimeField(allow_null=True)
    cancel_at_period_end = serializers.BooleanField()
    usage = PlanLimitSerializer(many=True)


class MySubscriptionView(TenantAdminAPIView):
    permission_classes: ClassVar[list] = [
        IsRealmPrincipal,
        HasPermission("tenant.subscription.view"),
    ]

    @extend_schema(responses={200: MySubscriptionSerializer})
    def get(self, request: Request) -> Response:
        tenant = request._request.tenant  # type: ignore[attr-defined]
        sub = current_subscription(tenant)
        usage = [
            {"resource": u.resource, "used": u.used, "limit": u.limit, "exceeded": u.exceeded}
            for u in tenant_usage(tenant)
        ]
        return Response(
            {
                "plan_code": sub.plan.code if sub else None,
                "plan_name": sub.plan.name if sub else None,
                "status": sub.status if sub else None,
                "trial_ends_at": sub.trial_ends_at if sub else None,
                "current_period_end": sub.current_period_end if sub else None,
                "cancel_at_period_end": sub.cancel_at_period_end if sub else False,
                "usage": usage,
            }
        )


class TenantModuleSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    description = serializers.CharField()
    is_core = serializers.BooleanField()
    entitled = serializers.BooleanField()
    enabled = serializers.BooleanField()


class ModuleToggleSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()


def _modules_payload(tenant: Any) -> list[dict[str, Any]]:
    entitled = entitled_module_codes(tenant)
    enabled = enabled_module_codes()
    return [
        {
            "code": m.code,
            "name": m.name,
            "description": m.description,
            "is_core": m.is_core,
            "entitled": m.code in entitled,
            "enabled": m.code in enabled,
        }
        for m in Module.objects.filter(is_active=True).order_by("-is_core", "code")
    ]


class TenantModulesView(TenantAdminAPIView):
    permission_classes: ClassVar[list] = [IsRealmPrincipal, HasPermission("tenant.module.view")]

    @extend_schema(responses={200: TenantModuleSerializer(many=True)})
    def get(self, request: Request) -> Response:
        return Response(_modules_payload(request._request.tenant))  # type: ignore[attr-defined]


class TenantModuleToggleView(TenantAdminAPIView):
    permission_classes: ClassVar[list] = [
        IsRealmPrincipal,
        HasPermission("tenant.module.manage_settings"),
    ]

    @extend_schema(
        request=ModuleToggleSerializer, responses={200: TenantModuleSerializer(many=True)}
    )
    def patch(self, request: Request, code: str) -> Response:
        data = ModuleToggleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        enabled = data.validated_data["enabled"]
        try:
            set_module_enabled(code, enabled)
        except ObjectDoesNotExist as exc:
            raise ApiError("Unknown module.", "not_found", 404) from exc
        except ModuleNotEntitled as exc:
            raise ApiError(str(exc), "module_not_in_plan", 403) from exc
        except ValueError as exc:
            raise ApiError(str(exc), "module_required", 400) from exc
        audit.record(
            "tenant.module_toggled",
            actor=request.user,
            target_type="modules.module",
            target_id=code,
            changes={"enabled": enabled},
        )
        return Response(_modules_payload(request._request.tenant))  # type: ignore[attr-defined]


class TenantAnnouncementSerializer(serializers.ModelSerializer):
    class Meta:
        model = Announcement
        fields = ["id", "title", "body", "severity", "starts_at", "ends_at"]
        read_only_fields = fields


class TenantAnnouncementsView(TenantAdminAPIView):
    """Active announcements for this store. Visible to every staff member."""

    @extend_schema(responses={200: TenantAnnouncementSerializer(many=True)})
    def get(self, request: Request) -> Response:
        items = active_announcements_for(request._request.tenant)  # type: ignore[attr-defined]
        return Response(TenantAnnouncementSerializer(items, many=True).data)
