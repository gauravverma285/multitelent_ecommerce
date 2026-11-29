"""Custom domain lifecycle: add -> publish DNS TXT -> verify -> (optionally) make primary.

Verification proves control of the domain:
    TXT  _commerce-verify.<domain>  =  "commerce-verify=<token>"

Routing (CNAME/A to the platform) and TLS issuance are server-side concerns handled at
deployment; a verified domain is only *served* once traffic reaches the platform.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.tenancy.models import Tenant, TenantDomain, domain_validator
from core.tenant_context import rls_bypass

TXT_PREFIX = "_commerce-verify"
TXT_VALUE_PREFIX = "commerce-verify="

#: (record name) -> iterable of TXT strings. Injected in tests.
TxtLookup = Callable[[str], Iterable[str]]


@dataclass(frozen=True, slots=True)
class DnsRecord:
    type: str
    name: str
    value: str


def verification_record(domain: TenantDomain) -> DnsRecord | None:
    if domain.kind != TenantDomain.Kind.CUSTOM or domain.is_verified:
        return None
    return DnsRecord(
        "TXT", f"{TXT_PREFIX}.{domain.domain}", f"{TXT_VALUE_PREFIX}{domain.verification_token}"
    )


def _dns_txt_lookup(name: str) -> list[str]:
    import dns.exception
    import dns.resolver

    try:
        answers = dns.resolver.resolve(name, "TXT", lifetime=5)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
        return []
    except dns.exception.Timeout:
        return []
    return [b"".join(r.strings).decode("utf-8", "replace") for r in answers]


def _normalize(raw: str) -> str:
    domain = (raw or "").strip().lower().rstrip(".")
    if domain.startswith(("http://", "https://")) or "/" in domain:
        raise ValidationError({"domain": "Enter a domain name only, without http:// or paths."})
    domain_validator(domain)
    root = settings.PLATFORM_ROOT_DOMAIN.lower()
    if domain == root or domain.endswith(f".{root}"):
        raise ValidationError({"domain": "Platform subdomains cannot be added as custom domains."})
    if domain in settings.PLATFORM_CONSOLE_HOSTS:
        raise ValidationError({"domain": "This domain is reserved."})
    return domain


def add_custom_domain(tenant: Tenant, raw_domain: str, *, actor=None) -> TenantDomain:  # type: ignore[no-untyped-def]
    domain = _normalize(raw_domain)
    with rls_bypass():
        try:
            with transaction.atomic():
                obj = TenantDomain.objects.create(
                    tenant=tenant,
                    domain=domain,
                    kind=TenantDomain.Kind.CUSTOM,
                    verification_token=secrets.token_urlsafe(24),
                )
        except IntegrityError as exc:
            raise ValidationError({"domain": "This domain is already in use."}) from exc
        audit.record(
            "tenant.domain_added", actor=actor, target=obj, changes={"tenant": tenant.slug}
        )
    return obj


def verify_domain(obj: TenantDomain, *, lookup: TxtLookup | None = None, actor=None) -> bool:  # type: ignore[no-untyped-def]
    record = verification_record(obj)
    if record is None:
        return obj.is_verified
    values = [v.strip().strip('"') for v in (lookup or _dns_txt_lookup)(record.name)]
    ok = record.value in values
    obj.last_checked_at = timezone.now()
    if ok:
        obj.verification_status = TenantDomain.Verification.VERIFIED
        obj.verified_at = obj.last_checked_at
    else:
        obj.verification_status = TenantDomain.Verification.FAILED
    with rls_bypass():
        obj.save(
            update_fields=["verification_status", "verified_at", "last_checked_at", "updated_at"]
        )
        audit.record(
            "tenant.domain_verified" if ok else "tenant.domain_verification_failed",
            actor=actor,
            target=obj,
            changes={"domain": obj.domain},
        )
    return ok


@transaction.atomic
def make_primary(obj: TenantDomain, *, actor=None) -> TenantDomain:  # type: ignore[no-untyped-def]
    if not obj.is_verified:
        raise ValidationError({"domain": "Only verified domains can be primary."})
    with rls_bypass():
        TenantDomain.objects.filter(tenant_id=obj.tenant_id, is_primary=True).exclude(
            pk=obj.pk
        ).update(is_primary=False)
        obj.is_primary = True
        obj.save(update_fields=["is_primary", "updated_at"])
        audit.record(
            "tenant.domain_primary", actor=actor, target=obj, changes={"domain": obj.domain}
        )
    return obj


def remove_domain(obj: TenantDomain, *, actor=None) -> None:  # type: ignore[no-untyped-def]
    if obj.kind == TenantDomain.Kind.SUBDOMAIN:
        raise ValidationError({"domain": "The platform subdomain cannot be removed."})
    if obj.is_primary:
        raise ValidationError({"domain": "Make another domain primary first."})
    with rls_bypass():
        audit.record(
            "tenant.domain_removed", actor=actor, target=obj, changes={"domain": obj.domain}
        )
        obj.delete()
