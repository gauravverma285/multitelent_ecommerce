"""``Authorization: Bearer ck_...`` for the public API."""

from __future__ import annotations

from typing import Any

from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle

from apps.public_api import services


class ApiKeyAuthentication(BaseAuthentication):
    def authenticate_header(self, request: Request) -> str:
        return 'Bearer realm="public-api"'

    def authenticate(self, request: Request) -> tuple[Any, Any] | None:
        header = get_authorization_header(request).decode(errors="replace").split()
        if not header:
            return None
        if len(header) != 2 or header[0].lower() != "bearer":
            raise exceptions.AuthenticationFailed("Send the key as: Authorization: Bearer <key>.")
        key = services.authenticate(header[1])
        if key is None:
            raise exceptions.AuthenticationFailed("This API key is not valid for this store.")
        return key.created_by, key


class HasScope(BasePermission):
    """The view's ``required_scopes[action]`` must be one of the key's scopes."""

    message = "This API key does not have the scope this endpoint needs."

    def has_permission(self, request: Request, view: Any) -> bool:
        key = request.auth
        scope = getattr(view, "required_scopes", {}).get(getattr(view, "action", "") or "")
        if scope is None or key is None or not hasattr(key, "scopes"):
            return False
        if scope not in key.scopes:
            self.message = f"This API key does not have the {scope} scope."
            return False
        return True


class ApiKeyRateThrottle(SimpleRateThrottle):
    scope = "public_api"

    def get_cache_key(self, request: Request, view: Any) -> str | None:
        key = request.auth
        if key is None or not hasattr(key, "pk"):
            return None
        return self.cache_format % {"scope": self.scope, "ident": str(key.pk)}
