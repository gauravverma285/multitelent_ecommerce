"""Tenant lifecycle services (platform-level; callers are platform code only)."""

from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import PrincipalType, User
from apps.audit import services as audit
from apps.modules.services import initialise_tenant_modules
from apps.rbac.services import assign_role, bootstrap_tenant_owner_role
from apps.tenancy.models import Tenant, TenantDomain
from core.tenant_context import rls_bypass, tenant_context


@dataclass(frozen=True, slots=True)
class TenantCreated:
    tenant: Tenant
    owner: User
    primary_domain: TenantDomain


def subdomain_for(slug: str) -> str:
    return f"{slug}.{settings.PLATFORM_ROOT_DOMAIN}"


@transaction.atomic
def create_tenant(
    *,
    slug: str,
    name: str,
    owner_email: str,
    owner_password: str,
    owner_first_name: str = "",
    owner_last_name: str = "",
    activate: bool = True,
) -> TenantCreated:
    slug = slug.strip()  # never silently rewrite: invalid slugs are rejected by validation
    if slug in settings.RESERVED_TENANT_SLUGS:
        raise ValidationError({"slug": "This subdomain is reserved."})

    with rls_bypass():
        tenant = Tenant(
            slug=slug,
            name=name,
            status=Tenant.Status.ACTIVE if activate else Tenant.Status.PENDING,
            activated_at=timezone.now() if activate else None,
        )
        tenant.full_clean()
        tenant.save()
        domain = TenantDomain(
            tenant=tenant,
            domain=subdomain_for(slug),
            kind=TenantDomain.Kind.SUBDOMAIN,
            is_primary=True,
            # Platform subdomains are verified by construction.
            verification_status=TenantDomain.Verification.VERIFIED,
            verified_at=timezone.now(),
        )
        domain.full_clean()
        domain.save()

    initialise_tenant_modules(tenant)
    owner_role = bootstrap_tenant_owner_role(tenant)

    with tenant_context(tenant):
        owner = User(
            principal_type=PrincipalType.TENANT_STAFF,
            email=owner_email,
            first_name=owner_first_name,
            last_name=owner_last_name,
            email_verified_at=timezone.now(),
        )
        validate_password(owner_password, owner)
        owner.set_password(owner_password)
        owner.save()
        assign_role(owner, owner_role)
        audit.record("tenant.created", target=tenant, changes={"slug": slug, "name": name})

    return TenantCreated(tenant=tenant, owner=owner, primary_domain=domain)


def set_tenant_status(tenant: Tenant, status: str) -> Tenant:
    if status not in Tenant.Status.values:
        raise ValidationError({"status": "Unknown status."})
    with rls_bypass():
        tenant.status = status
        now = timezone.now()
        if status == Tenant.Status.ACTIVE and tenant.activated_at is None:
            tenant.activated_at = now
        if status == Tenant.Status.SUSPENDED:
            tenant.suspended_at = now
        tenant.save()
    return tenant
