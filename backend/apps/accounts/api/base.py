"""Base API views per audience namespace.

Every API view MUST derive from one of these. They pin:
* the host kind the view may be served on (console vs tenant host; otherwise 404),
* the authentication realm (token audience),
* deny-by-default permissions.
"""

from __future__ import annotations

from typing import Any, ClassVar

from rest_framework import exceptions, generics, permissions, viewsets
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.accounts.realms import REALMS, Realm


class IsRealmPrincipal(permissions.BasePermission):
    """Authenticated AND of the principal type bound to the view's realm."""

    def has_permission(self, request: Request, view: Any) -> bool:
        user = request.user
        if not (user and user.is_authenticated):
            return False
        return user.principal_type == REALMS[Realm(view.auth_realm)].principal_type


class DenyAll(permissions.BasePermission):
    """Used for viewset actions that did not declare a permission (fail closed)."""

    def has_permission(self, request: Request, view: Any) -> bool:
        return False


class RealmViewMixin:
    auth_realm: ClassVar[Realm]
    permission_classes: ClassVar[list[type[permissions.BasePermission]]] = [IsRealmPrincipal]

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        spec = REALMS[self.auth_realm]
        if getattr(request._request, "host_kind", None) != spec.host_kind:
            # Do not reveal that the endpoint exists on the wrong host.
            raise exceptions.NotFound()
        super().initial(request, *args, **kwargs)  # type: ignore[misc]


class PlatformAPIView(RealmViewMixin, APIView):
    auth_realm = Realm.PLATFORM


class TenantAdminAPIView(RealmViewMixin, APIView):
    auth_realm = Realm.TENANT_STAFF


class StoreAPIView(RealmViewMixin, APIView):
    auth_realm = Realm.CUSTOMER


class SellerAPIView(RealmViewMixin, APIView):
    """Marketplace sellers (Phase 9): own data only, enforced by the marketplace services."""

    auth_realm = Realm.SELLER


class SellerViewSet(RealmViewMixin, viewsets.GenericViewSet):
    auth_realm = Realm.SELLER


class TenantAdminGenericAPIView(RealmViewMixin, generics.GenericAPIView):
    auth_realm = Realm.TENANT_STAFF


class TenantAdminViewSet(RealmViewMixin, viewsets.GenericViewSet):
    """Base for tenant-admin CRUD. Querysets come from tenant-scoped managers;
    ``perform_create`` never accepts a tenant from the payload."""

    auth_realm = Realm.TENANT_STAFF

    def perform_create(self, serializer: Any) -> None:
        serializer.save(tenant=self.request._request.tenant)  # type: ignore[attr-defined]


class PlatformViewSet(RealmViewMixin, viewsets.GenericViewSet):
    auth_realm = Realm.PLATFORM

    #: {action: permission code}; the action's code is required in addition to the realm.
    action_permissions: ClassVar[dict[str, str]] = {}

    def get_permissions(self) -> list[permissions.BasePermission]:
        from apps.rbac.permissions import HasPermission

        code = self.action_permissions.get(getattr(self, "action", "") or "")
        if code is None:
            # Unmapped actions are denied: every platform action must declare a permission.
            return [IsRealmPrincipal(), DenyAll()]
        return [IsRealmPrincipal(), HasPermission(code)()]


class CrossTenantMixin:
    """For platform views that read or write tenant-owned rows.

    Row Level Security is bypassed only for the handler, i.e. AFTER host,
    authentication and permission checks have passed, and only for the request.
    """

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        from contextlib import ExitStack

        from core.tenant_context import rls_bypass

        super().initial(request, *args, **kwargs)  # type: ignore[misc]
        stack = ExitStack()
        stack.enter_context(rls_bypass())
        self._rls_bypass_stack = stack

    def _close_bypass(self, exc: BaseException | None = None) -> None:
        stack = getattr(self, "_rls_bypass_stack", None)
        if stack is not None:
            self._rls_bypass_stack = None
            if exc is None:
                stack.close()
            else:
                # Roll back the bypass savepoint together with the failed handler.
                stack.__exit__(type(exc), exc, exc.__traceback__)

    def handle_exception(self, exc: Exception) -> Any:
        self._close_bypass(exc)
        return super().handle_exception(exc)  # type: ignore[misc]

    def finalize_response(self, request: Request, response: Any, *args: Any, **kwargs: Any) -> Any:
        self._close_bypass()
        return super().finalize_response(request, response, *args, **kwargs)  # type: ignore[misc]


class TenantAdminModelViewSet(RealmViewMixin, viewsets.GenericViewSet):
    """Tenant-admin viewset with per-action permission codes (see PlatformViewSet)."""

    auth_realm = Realm.TENANT_STAFF
    action_permissions: ClassVar[dict[str, str]] = {}

    def get_permissions(self) -> list[permissions.BasePermission]:
        from apps.rbac.permissions import HasPermission

        code = self.action_permissions.get(getattr(self, "action", "") or "")
        if code is None:
            return [IsRealmPrincipal(), DenyAll()]
        return [IsRealmPrincipal(), HasPermission(code)()]
