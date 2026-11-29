"""Audit log browsers: platform-wide and tenant-scoped."""

from __future__ import annotations

from typing import Any, ClassVar

from django.db.models import QuerySet
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import CrossTenantMixin, PlatformViewSet, TenantAdminModelViewSet
from apps.audit.models import AuditLog
from core.api.pagination import DefaultCursorPagination


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = [
            "id",
            "created_at",
            "action",
            "actor_type",
            "actor_user_id",
            "target_type",
            "target_id",
            "changes",
            "ip_address",
            "request_id",
        ]
        read_only_fields = fields


class PlatformAuditLogSerializer(AuditLogSerializer):
    tenant_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta(AuditLogSerializer.Meta):
        fields = [*AuditLogSerializer.Meta.fields, "tenant_id"]
        read_only_fields = fields


_PARAMS = [
    OpenApiParameter("action", str, description="Exact action or prefix ending in '*'"),
    OpenApiParameter("actor", str, description="Actor user id"),
    OpenApiParameter("since", str, description="ISO 8601 datetime"),
    OpenApiParameter("until", str, description="ISO 8601 datetime"),
]


def _filter(qs: QuerySet[AuditLog], request: Request) -> QuerySet[AuditLog]:
    p = request.query_params
    if action_q := p.get("action"):
        qs = (
            qs.filter(action__startswith=action_q[:-1])
            if action_q.endswith("*")
            else qs.filter(action=action_q)
        )
    if actor := p.get("actor"):
        qs = qs.filter(actor_user_id=actor)
    if (since := parse_datetime(p.get("since", ""))) is not None:
        qs = qs.filter(created_at__gte=since)
    if (until := parse_datetime(p.get("until", ""))) is not None:
        qs = qs.filter(created_at__lt=until)
    return qs


class PlatformAuditLogViewSet(CrossTenantMixin, mixins.ListModelMixin, PlatformViewSet):
    serializer_class = PlatformAuditLogSerializer
    pagination_class = DefaultCursorPagination
    action_permissions: ClassVar[dict[str, str]] = {"list": "platform.audit.view"}

    def get_queryset(self):  # type: ignore[no-untyped-def]
        qs = _filter(AuditLog.objects.all(), self.request)
        tenant = self.request.query_params.get("tenant")
        if tenant == "platform":
            qs = qs.filter(tenant__isnull=True)
        elif tenant:
            qs = qs.filter(tenant__slug=tenant)
        return qs

    @extend_schema(
        parameters=[*_PARAMS, OpenApiParameter("tenant", str, description="Slug or 'platform'")]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)


class TenantAuditLogViewSet(mixins.ListModelMixin, TenantAdminModelViewSet):
    """Only the current tenant's entries (tenant-scoped manager + RLS)."""

    serializer_class = AuditLogSerializer
    pagination_class = DefaultCursorPagination
    action_permissions: ClassVar[dict[str, str]] = {"list": "audit.log.view"}

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return _filter(AuditLog.objects.all(), self.request)

    @extend_schema(parameters=_PARAMS)
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)
