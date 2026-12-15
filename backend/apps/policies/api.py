"""Store policies: admin editing and public pages (Phase 16)."""

from __future__ import annotations

from typing import Any, ClassVar

from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import StoreAPIView, TenantAdminAPIView
from apps.policies import services
from apps.policies.models import StorePolicy
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError


def _raise(exc: services.PolicyError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


class PolicySummarySerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=StorePolicy.Kind.choices)
    label = serializers.CharField()
    exists = serializers.BooleanField()
    title = serializers.CharField(allow_blank=True)
    published = serializers.BooleanField()
    updated_at = serializers.DateTimeField(allow_null=True)
    published_at = serializers.DateTimeField(allow_null=True)
    placeholders = serializers.ListField(child=serializers.CharField())


class PolicySerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=StorePolicy.Kind.choices)
    title = serializers.CharField()
    body = serializers.CharField()
    published = serializers.BooleanField()
    updated_at = serializers.DateTimeField()
    published_at = serializers.DateTimeField(allow_null=True)
    placeholders = serializers.ListField(child=serializers.CharField())


class PolicyWriteSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200, allow_blank=True)
    body = serializers.CharField(
        max_length=services.MAX_BODY + 1000, allow_blank=True, trim_whitespace=False
    )


class PolicyPublishSerializer(serializers.Serializer):
    published = serializers.BooleanField()


class PolicyTemplateSerializer(serializers.Serializer):
    title = serializers.CharField()
    body = serializers.CharField()


def _detail(p: StorePolicy) -> dict[str, Any]:
    return PolicySerializer(
        {
            "kind": p.kind,
            "title": p.title,
            "body": p.body,
            "published": p.published,
            "updated_at": p.updated_at,
            "published_at": p.published_at,
            "placeholders": services.placeholders(p.body),
        }
    ).data


class _PolicyAdminView(TenantAdminAPIView):
    write_permission = "policies.policy.edit"

    def get_permissions(self):  # type: ignore[no-untyped-def]
        code = "policies.policy.view" if self.request.method == "GET" else self.write_permission
        return [*super().get_permissions(), HasPermission(code)()]


class PolicyListView(_PolicyAdminView):
    @extend_schema(responses={200: PolicySummarySerializer(many=True)})
    def get(self, request: Request) -> Response:
        return Response(PolicySummarySerializer(services.admin_list(), many=True).data)


class PolicyDetailView(_PolicyAdminView):
    @extend_schema(responses={200: PolicySerializer})
    def get(self, request: Request, kind: str) -> Response:
        try:
            policy = services.get(kind)
        except services.PolicyError as exc:
            _raise(exc)
        if policy is None:
            raise ApiError("This policy has not been written yet.", "not_found", 404)
        return Response(_detail(policy))

    @extend_schema(request=PolicyWriteSerializer, responses={200: PolicySerializer})
    def put(self, request: Request, kind: str) -> Response:
        data = PolicyWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            policy = services.save(request.user, kind, **data.validated_data)
        except services.PolicyError as exc:
            _raise(exc)
        return Response(_detail(policy))


class PolicyPublishView(_PolicyAdminView):
    write_permission = "policies.policy.publish"

    @extend_schema(request=PolicyPublishSerializer, responses={200: PolicySerializer})
    def post(self, request: Request, kind: str) -> Response:
        data = PolicyPublishSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            policy = services.set_published(request.user, kind, data.validated_data["published"])
        except services.PolicyError as exc:
            _raise(exc)
        return Response(_detail(policy))


class PolicyTemplateView(_PolicyAdminView):
    @extend_schema(responses={200: PolicyTemplateSerializer})
    def get(self, request: Request, kind: str) -> Response:
        try:
            return Response(PolicyTemplateSerializer(services.template(kind)).data)
        except services.PolicyError as exc:
            _raise(exc)
            raise  # unreachable; for type checkers


class PublicPolicySerializer(serializers.Serializer):
    kind = serializers.CharField()
    title = serializers.CharField()
    body = serializers.CharField()
    updated_at = serializers.DateTimeField()


class PublicPolicyView(StoreAPIView):
    """A published policy. Drafts are never exposed."""

    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]

    @extend_schema(responses={200: PublicPolicySerializer})
    def get(self, request: Request, kind: str) -> Response:
        try:
            p = services.public_get(kind)
        except services.PolicyError as exc:
            _raise(exc)
        response = Response(
            PublicPolicySerializer(
                {"kind": p.kind, "title": p.title, "body": p.body, "updated_at": p.updated_at}
            ).data
        )
        response["Cache-Control"] = "public, max-age=60"
        response["Vary"] = "Host"
        return response
