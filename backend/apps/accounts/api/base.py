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


class TenantAdminGenericAPIView(RealmViewMixin, generics.GenericAPIView):
    auth_realm = Realm.TENANT_STAFF


class TenantAdminViewSet(RealmViewMixin, viewsets.GenericViewSet):
    """Base for tenant-admin CRUD. Querysets come from tenant-scoped managers;
    ``perform_create`` never accepts a tenant from the payload."""

    auth_realm = Realm.TENANT_STAFF

    def perform_create(self, serializer: Any) -> None:
        serializer.save(tenant=self.request._request.tenant)  # type: ignore[attr-defined]
