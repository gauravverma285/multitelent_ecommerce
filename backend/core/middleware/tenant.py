"""Host-based tenant resolution + database context.

The tenant is ALWAYS derived from the request Host header, matched against
verified ``TenantDomain`` rows (or the configured console host). Client-sent
tenant identifiers are never used for resolution.

The whole request then runs inside ``tenant_context`` / ``platform_context``,
i.e. inside one transaction with the RLS settings applied.
"""

from __future__ import annotations

from collections.abc import Callable

import structlog
from django.conf import settings
from django.http import HttpRequest, HttpResponse, JsonResponse

from core.middleware.request_id import get_request_id
from core.tenant_context import platform_context, tenant_context

# Paths served on any host without tenant resolution (no tenant data).
EXEMPT_PREFIXES = ("/healthz", "/readyz")
DOCS_PREFIXES = ("/api/docs", "/api/schema")


def _problem(status: int, code: str, detail: str) -> JsonResponse:
    return JsonResponse(
        {
            "type": f"urn:problem:{code}",
            "code": code,
            "detail": detail,
            "fields": {},
            "request_id": get_request_id(),
        },
        status=status,
    )


def request_host(request: HttpRequest) -> str:
    """The Host used for tenant resolution.

    ``X-Forwarded-Host`` is honoured ONLY when TRUST_X_FORWARDED_HOST is set,
    which is meant for local development where Next.js dev rewrites proxy /api
    to Django. Behind Nginx (Docker/production) the Host header is set by the
    proxy and the forwarded header must not be trusted.
    """
    if settings.TRUST_X_FORWARDED_HOST:
        forwarded = request.META.get("HTTP_X_FORWARDED_HOST", "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return request.META.get("HTTP_HOST", "")


class TenantContextMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        from apps.tenancy.resolver import HostKind, resolve_host

        request.tenant = None  # type: ignore[attr-defined]
        request.host_kind = None  # type: ignore[attr-defined]

        path = request.path
        if (
            path.startswith(EXEMPT_PREFIXES)
            or (settings.API_DOCS_ENABLED and path.startswith(DOCS_PREFIXES))
            or (settings.DEBUG and path.startswith(settings.MEDIA_URL))
        ):
            return self.get_response(request)

        resolution = resolve_host(request_host(request))
        if resolution is None:
            return _problem(404, "unknown_host", "This domain is not served by the platform.")

        request.host_kind = resolution.kind  # type: ignore[attr-defined]

        if resolution.kind is HostKind.PLATFORM:
            with platform_context():
                return self.get_response(request)

        tenant = resolution.tenant
        assert tenant is not None
        if not tenant.is_active:
            return _problem(403, "tenant_unavailable", "This store is currently unavailable.")

        request.tenant = tenant  # type: ignore[attr-defined]
        structlog.contextvars.bind_contextvars(tenant_id=str(tenant.pk))
        with tenant_context(tenant):
            return self.get_response(request)
