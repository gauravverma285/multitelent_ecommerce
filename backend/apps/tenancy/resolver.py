"""Resolve an HTTP Host header to the platform console or a tenant."""

from __future__ import annotations

import enum
import re
import uuid
from dataclasses import dataclass

from django.conf import settings

from apps.tenancy.models import Tenant, TenantDomain
from core.cache import PlatformCache

_HOST_RE = re.compile(r"^[a-z0-9.-]{1,253}$")
_cache = PlatformCache("tenancy.host")
_POSITIVE_TTL = 300
_NEGATIVE_TTL = 30
_MISS = "-"


class HostKind(enum.StrEnum):
    PLATFORM = "platform"
    TENANT = "tenant"


@dataclass(frozen=True, slots=True)
class Resolution:
    kind: HostKind
    tenant: Tenant | None = None


def normalize_host(raw: str) -> str | None:
    host = (raw or "").strip().lower()
    if host.startswith("["):  # IPv6 literal: never a tenant host
        return None
    host = host.split(":", 1)[0].rstrip(".")
    if not host or not _HOST_RE.match(host) or ".." in host:
        return None
    return host


def resolve_host(raw_host: str) -> Resolution | None:
    host = normalize_host(raw_host)
    if host is None:
        return None
    if host in settings.PLATFORM_CONSOLE_HOSTS:
        return Resolution(kind=HostKind.PLATFORM)

    cached = _cache.get(host)
    if cached == _MISS:
        return None
    tenant: Tenant | None = None
    if cached is not None:
        tenant = _tenant_snapshot(cached)
    if tenant is None:
        domain = (
            TenantDomain.objects.select_related("tenant")
            .filter(domain=host, verification_status=TenantDomain.Verification.VERIFIED)
            .first()
        )
        if domain is None:
            _cache.set(host, _MISS, _NEGATIVE_TTL)
            return None
        tenant = domain.tenant
        _cache.set(host, str(tenant.pk), _POSITIVE_TTL)
        _cache.set(f"tenant:{tenant.pk}", _serialize(tenant), _POSITIVE_TTL)
    return Resolution(kind=HostKind.TENANT, tenant=tenant)


def _serialize(t: Tenant) -> dict[str, object]:
    return {
        "id": str(t.pk),
        "slug": t.slug,
        "name": t.name,
        "status": t.status,
        "default_currency": t.default_currency,
        "default_locale": t.default_locale,
        "timezone": t.timezone,
    }


def _tenant_snapshot(tenant_id: str) -> Tenant | None:
    data = _cache.get(f"tenant:{tenant_id}")
    if not data:
        tenant = Tenant.objects.filter(pk=tenant_id).first()
        if tenant is not None:
            _cache.set(f"tenant:{tenant.pk}", _serialize(tenant), _POSITIVE_TTL)
        return tenant
    tenant = Tenant(
        id=uuid.UUID(data["id"]),
        slug=data["slug"],
        name=data["name"],
        status=data["status"],
        default_currency=data["default_currency"],
        default_locale=data["default_locale"],
        timezone=data["timezone"],
    )
    tenant._state.adding = False
    tenant._state.db = "default"
    return tenant


def invalidate_tenant(tenant_id: uuid.UUID | str) -> None:
    _cache.delete(f"tenant:{tenant_id}")
    for domain in TenantDomain.objects.filter(tenant_id=tenant_id).values_list("domain", flat=True):
        _cache.delete(domain)


def invalidate_host(domain: str) -> None:
    _cache.delete(domain)
