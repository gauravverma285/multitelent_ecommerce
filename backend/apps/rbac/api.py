"""Roles, staff, overrides and teams — one implementation bound to two realms.

``Tenant*`` viewsets live under /api/v1/admin (store staff); ``Platform*`` under
/api/v1/platform (platform staff). The governance service enforces escalation,
system-role and self-administration rules for both.
"""

from __future__ import annotations

from typing import Any, ClassVar

from django.db.models import Count, Prefetch
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema, extend_schema_field
from rest_framework import mixins, serializers, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import PlatformViewSet, TenantAdminModelViewSet
from apps.accounts.models import PrincipalType, User
from apps.audit import services as audit
from apps.rbac import governance
from apps.rbac.models import (
    DataScope,
    Permission,
    PermissionLevel,
    Role,
    RolePermission,
    Team,
    TeamMembership,
    UserPermissionOverride,
    UserRole,
)
from apps.rbac.selectors import bump_rbac_version, scope_queryset
from core.api.exceptions import ApiError
from core.api.pagination import SmallPagePagination


def _raise(exc: governance.RbacError) -> None:
    raise ApiError(exc.detail, exc.code, exc.status) from exc


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------
class PermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Permission
        fields = ["code", "module_code", "resource", "action", "description"]
        read_only_fields = fields


class GrantSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=150)
    data_scope = serializers.ChoiceField(choices=DataScope.choices, default=DataScope.ALL)


class RoleSerializer(serializers.ModelSerializer):
    grants = serializers.SerializerMethodField()
    holders = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Role
        fields = ["id", "name", "slug", "description", "is_system", "grants", "holders"]
        read_only_fields = fields

    @extend_schema_field(GrantSerializer(many=True))
    def get_grants(self, obj: Role) -> list[dict[str, str]]:
        return [{"code": g.permission.code, "data_scope": g.data_scope} for g in obj.grants.all()]


class RoleWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    description = serializers.CharField(
        max_length=255, required=False, allow_blank=True, default=""
    )
    grants = GrantSerializer(many=True, required=False)


class RoleRefSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    slug = serializers.CharField()
    is_system = serializers.BooleanField()


class OverrideSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=150)
    effect = serializers.ChoiceField(choices=UserPermissionOverride.Effect.choices)
    data_scope = serializers.ChoiceField(choices=DataScope.choices, default=DataScope.ALL)


class TeamRefSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()


class StaffSerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField()
    overrides = serializers.SerializerMethodField()
    teams = serializers.SerializerMethodField()
    invitation_pending = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "status",
            "last_login",
            "created_at",
            "mfa_enabled",
            "invitation_pending",
            "roles",
            "overrides",
            "teams",
        ]
        read_only_fields = fields

    @extend_schema_field(RoleRefSerializer(many=True))
    def get_roles(self, obj: User) -> list[dict[str, Any]]:
        return [
            {
                "id": link.role.pk,
                "name": link.role.name,
                "slug": link.role.slug,
                "is_system": link.role.is_system,
            }
            for link in obj.role_links.all()
        ]

    @extend_schema_field(OverrideSerializer(many=True))
    def get_overrides(self, obj: User) -> list[dict[str, str]]:
        return [
            {"code": o.permission.code, "effect": o.effect, "data_scope": o.data_scope}
            for o in obj.permission_overrides.all()
        ]

    @extend_schema_field(TeamRefSerializer(many=True))
    def get_teams(self, obj: User) -> list[dict[str, Any]]:
        return [{"id": m.team.pk, "name": m.team.name} for m in obj.team_memberships.all()]

    def get_invitation_pending(self, obj: User) -> bool:
        return not obj.has_usable_password()


class StaffInviteSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    first_name = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    last_name = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    role_ids = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)


class StaffUpdateSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=100, required=False, allow_blank=True)


class StaffStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=User.Status.choices)


class RoleIdsSerializer(serializers.Serializer):
    role_ids = serializers.ListField(child=serializers.UUIDField())


class OverridesWriteSerializer(serializers.Serializer):
    overrides = OverrideSerializer(many=True)


class TeamSerializer(serializers.ModelSerializer):
    member_ids = serializers.SerializerMethodField()

    class Meta:
        model = Team
        fields = ["id", "name", "slug", "description", "member_ids"]
        read_only_fields = fields

    @extend_schema_field(serializers.ListField(child=serializers.UUIDField()))
    def get_member_ids(self, obj: Team) -> list[str]:
        return [str(m.user_id) for m in obj.memberships.all()]


class TeamWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    description = serializers.CharField(
        max_length=255, required=False, allow_blank=True, default=""
    )
    member_ids = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)


# ---------------------------------------------------------------------------
# Shared implementations
# ---------------------------------------------------------------------------
class _PermissionCatalog(mixins.ListModelMixin):
    serializer_class = PermissionSerializer
    pagination_class = None
    level: ClassVar[str]

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return Permission.objects.filter(is_active=True, level=self.level).order_by(
            "module_code", "resource", "action"
        )


class _Roles(mixins.ListModelMixin, mixins.RetrieveModelMixin):
    serializer_class = RoleSerializer
    pagination_class = None

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return (
            Role.objects.annotate(holders=Count("user_links", distinct=True))
            .prefetch_related(
                Prefetch("grants", queryset=RolePermission.objects.select_related("permission"))
            )
            .order_by("-is_system", "name")
        )

    def _detail(self, role: Role) -> Response:
        return Response(RoleSerializer(self.get_queryset().get(pk=role.pk)).data)

    @extend_schema(request=RoleWriteSerializer, responses={201: RoleSerializer})
    def create(self, request: Request) -> Response:
        data = RoleWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        try:
            role = governance.create_role(
                request.user,
                name=v["name"],
                description=v["description"],
                grants={g["code"]: g.get("data_scope", DataScope.ALL) for g in v.get("grants", [])},
            )
        except governance.RbacError as exc:
            _raise(exc)
        response = self._detail(role)
        response.status_code = status.HTTP_201_CREATED
        return response

    @extend_schema(request=RoleWriteSerializer, responses={200: RoleSerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        role = self.get_object()
        data = RoleWriteSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        try:
            governance.update_role(
                request.user,
                role,
                name=v.get("name"),
                description=v.get("description"),
                grants={g["code"]: g.get("data_scope", DataScope.ALL) for g in v["grants"]}
                if "grants" in v
                else None,
            )
        except governance.RbacError as exc:
            _raise(exc)
        return self._detail(role)

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        try:
            governance.delete_role(request.user, self.get_object())
        except governance.RbacError as exc:
            _raise(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)


class _Staff(mixins.ListModelMixin, mixins.RetrieveModelMixin):
    serializer_class = StaffSerializer
    pagination_class = SmallPagePagination
    principal: ClassVar[str]
    view_permission: ClassVar[str]

    def get_queryset(self):  # type: ignore[no-untyped-def]
        qs = (
            User.objects.filter(principal_type=self.principal)
            .prefetch_related(
                Prefetch("role_links", queryset=UserRole.objects.select_related("role")),
                Prefetch(
                    "permission_overrides",
                    queryset=UserPermissionOverride.objects.select_related("permission"),
                ),
                Prefetch(
                    "team_memberships", queryset=TeamMembership.objects.select_related("team")
                ),
            )
            .order_by("email")
        )
        if q := self.request.query_params.get("q", "").strip():
            qs = qs.filter(email__icontains=q)
        # Data scope: "own" sees only themselves, "team" their teammates, "all" everyone.
        return scope_queryset(qs, self.request.user, self.view_permission, owner_field="pk")

    def _target(self) -> User:
        return self.get_object()

    def _fresh(self, user: User) -> Response:
        return Response(StaffSerializer(self.get_queryset().get(pk=user.pk)).data)

    @extend_schema(request=StaffInviteSerializer, responses={201: StaffSerializer})
    def create(self, request: Request) -> Response:
        data = StaffInviteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        roles = list(Role.objects.filter(pk__in=v["role_ids"]))
        if len(roles) != len(set(v["role_ids"])):
            raise ApiError("Unknown role.", "not_found", 404)
        try:
            user = governance.invite_staff(
                request.user,
                email=v["email"],
                first_name=v["first_name"],
                last_name=v["last_name"],
                roles=roles,
            )
        except governance.RbacError as exc:
            _raise(exc)
        response = self._fresh(user)
        response.status_code = status.HTTP_201_CREATED
        return response

    @extend_schema(request=StaffUpdateSerializer, responses={200: StaffSerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        user = self._target()
        data = StaffUpdateSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        for field, value in data.validated_data.items():
            setattr(user, field, value)
        user.save(update_fields=[*data.validated_data.keys(), "updated_at"])
        audit.record(
            "rbac.staff_updated", actor=request.user, target=user, changes=data.validated_data
        )
        return self._fresh(user)

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        try:
            governance.remove_staff(request.user, self._target())
        except governance.RbacError as exc:
            _raise(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=StaffStatusSerializer, responses={200: StaffSerializer})
    @action(detail=True, methods=["post"], url_path="status")
    def set_status(self, request: Request, pk: str | None = None) -> Response:
        data = StaffStatusSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            user = governance.set_staff_status(
                request.user, self._target(), data.validated_data["status"]
            )
        except governance.RbacError as exc:
            _raise(exc)
        return self._fresh(user)

    @extend_schema(request=RoleIdsSerializer, responses={200: StaffSerializer})
    @action(detail=True, methods=["put"], url_path="roles")
    def set_roles(self, request: Request, pk: str | None = None) -> Response:
        user = self._target()
        data = RoleIdsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        roles = list(Role.objects.filter(pk__in=data.validated_data["role_ids"]))
        if len(roles) != len(set(data.validated_data["role_ids"])):
            raise ApiError("Unknown role.", "not_found", 404)
        try:
            governance.set_user_roles(request.user, user, roles)
        except governance.RbacError as exc:
            _raise(exc)
        return self._fresh(user)

    @extend_schema(request=OverridesWriteSerializer, responses={200: StaffSerializer})
    @action(detail=True, methods=["put"], url_path="overrides")
    def set_overrides(self, request: Request, pk: str | None = None) -> Response:
        user = self._target()
        data = OverridesWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        specs = [governance.OverrideSpec(**o) for o in data.validated_data["overrides"]]
        try:
            governance.set_user_overrides(request.user, user, specs)
        except governance.RbacError as exc:
            _raise(exc)
        return self._fresh(user)

    @extend_schema(request=None, responses={202: None})
    @action(detail=True, methods=["post"], url_path="resend-invitation")
    def resend_invitation(self, request: Request, pk: str | None = None) -> Response:
        user = self._target()
        if user.has_usable_password():
            raise ApiError(
                "This person has already accepted the invitation.", "already_active", 409
            )
        governance.send_invitation(user)
        audit.record("rbac.invitation_resent", actor=request.user, target=user)
        return Response(status=status.HTTP_202_ACCEPTED)


# ---------------------------------------------------------------------------
# Tenant bindings (/api/v1/admin)
# ---------------------------------------------------------------------------
_TENANT_ROLE_PERMS = {
    "list": "rbac.role.view",
    "retrieve": "rbac.role.view",
    "create": "rbac.role.create",
    "partial_update": "rbac.role.edit",
    "destroy": "rbac.role.delete",
}
_TENANT_STAFF_PERMS = {
    "list": "staff.user.view",
    "retrieve": "staff.user.view",
    "create": "staff.user.create",
    "partial_update": "staff.user.edit",
    "set_status": "staff.user.edit",
    "set_roles": "staff.user.edit",
    "set_overrides": "staff.user.edit",
    "resend_invitation": "staff.user.create",
    "destroy": "staff.user.delete",
}


class TenantPermissionCatalogViewSet(_PermissionCatalog, TenantAdminModelViewSet):
    level = PermissionLevel.TENANT
    action_permissions: ClassVar[dict[str, str]] = {"list": "rbac.role.view"}


class TenantRoleViewSet(_Roles, TenantAdminModelViewSet):
    action_permissions: ClassVar[dict[str, str]] = _TENANT_ROLE_PERMS


class TenantStaffViewSet(_Staff, TenantAdminModelViewSet):
    principal = PrincipalType.TENANT_STAFF
    view_permission = "staff.user.view"
    action_permissions: ClassVar[dict[str, str]] = _TENANT_STAFF_PERMS


class TenantTeamViewSet(mixins.ListModelMixin, TenantAdminModelViewSet):
    serializer_class = TeamSerializer
    pagination_class = None
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "staff.team.view",
        "create": "staff.team.edit",
        "partial_update": "staff.team.edit",
        "destroy": "staff.team.edit",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return Team.objects.prefetch_related("memberships").order_by("name")

    def _save(self, team: Team, data: dict[str, Any]) -> Team:
        members = list(
            User.objects.filter(
                pk__in=data.get("member_ids", []), principal_type=PrincipalType.TENANT_STAFF
            )
        )
        if len(members) != len(set(data.get("member_ids", []))):
            raise ApiError("Unknown staff member.", "not_found", 404)
        team.name = data.get("name", team.name)
        team.description = data.get("description", team.description)
        if not team.slug:
            from django.utils.text import slugify

            base = slugify(team.name)[:90] or "team"
            slug, n = base, 2
            while Team.objects.filter(slug=slug).exists():
                slug, n = f"{base}-{n}", n + 1
            team.slug = slug
        team.save()
        if "member_ids" in data:
            TeamMembership.objects.filter(team=team).delete()
            TeamMembership.objects.bulk_create(
                [TeamMembership(team=team, user=m, tenant_id=team.tenant_id) for m in members]
            )
        bump_rbac_version(team.tenant_id)
        return team

    @extend_schema(request=TeamWriteSerializer, responses={201: TeamSerializer})
    def create(self, request: Request) -> Response:
        data = TeamWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        team = self._save(Team(), data.validated_data)
        audit.record("rbac.team_created", actor=request.user, target=team)
        return Response(
            TeamSerializer(self.get_queryset().get(pk=team.pk)).data, status=status.HTTP_201_CREATED
        )

    @extend_schema(request=TeamWriteSerializer, responses={200: TeamSerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        data = TeamWriteSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        team = self._save(get_object_or_404(self.get_queryset(), pk=pk), data.validated_data)
        audit.record("rbac.team_updated", actor=request.user, target=team)
        return Response(TeamSerializer(self.get_queryset().get(pk=team.pk)).data)

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        team = get_object_or_404(self.get_queryset(), pk=pk)
        audit.record(
            "rbac.team_deleted", actor=request.user, target=team, changes={"name": team.name}
        )
        team.delete()
        bump_rbac_version(request.user.tenant_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Platform bindings (/api/v1/platform)
# ---------------------------------------------------------------------------
class PlatformPermissionCatalogViewSet(_PermissionCatalog, PlatformViewSet):
    level = PermissionLevel.PLATFORM
    action_permissions: ClassVar[dict[str, str]] = {"list": "platform.role.view"}


class PlatformRoleViewSet(_Roles, PlatformViewSet):
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "platform.role.view",
        "retrieve": "platform.role.view",
        "create": "platform.role.create",
        "partial_update": "platform.role.edit",
        "destroy": "platform.role.delete",
    }


class PlatformStaffViewSet(_Staff, PlatformViewSet):
    principal = PrincipalType.PLATFORM_STAFF
    view_permission = "platform.staff.view"
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "platform.staff.view",
        "retrieve": "platform.staff.view",
        "create": "platform.staff.create",
        "partial_update": "platform.staff.edit",
        "set_status": "platform.staff.edit",
        "set_roles": "platform.staff.edit",
        "set_overrides": "platform.staff.edit",
        "resend_invitation": "platform.staff.create",
        "destroy": "platform.staff.delete",
    }
