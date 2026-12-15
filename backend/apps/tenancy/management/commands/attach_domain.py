"""Attach a custom domain to a store without the DNS TXT check (server operators only).

    python manage.py attach_domain --store demo --domain staging.eco.atro.in [--primary]

For hosts the operator controls (staging, a store moved from another platform). The normal path
is the console, where the store proves ownership with a DNS TXT record; running this command
needs shell access to the server, and it is recorded in the audit log.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.audit import services as audit
from apps.tenancy.domains import add_custom_domain, make_primary
from apps.tenancy.models import Tenant, TenantDomain
from core.tenant_context import rls_bypass


class Command(BaseCommand):
    help = "Attach a verified custom domain to a store (operator command, no DNS check)."

    def add_arguments(self, parser):  # type: ignore[no-untyped-def]
        parser.add_argument("--store", required=True, help="Store slug.")
        parser.add_argument("--domain", required=True)
        parser.add_argument("--primary", action="store_true", help="Also make it the primary.")

    def handle(self, *args, **options):  # type: ignore[no-untyped-def]
        tenant = Tenant.objects.filter(slug=options["store"]).first()
        if tenant is None:
            raise CommandError(f"No store with slug {options['store']!r}.")
        with rls_bypass():
            existing = TenantDomain.objects.filter(domain=options["domain"].lower()).first()
        if existing is not None and existing.tenant_id != tenant.pk:
            raise CommandError("This domain belongs to another store.")
        try:
            domain = existing or add_custom_domain(tenant, options["domain"])
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages)) from exc
        if not domain.is_verified:
            with rls_bypass():
                domain.verification_status = TenantDomain.Verification.VERIFIED
                domain.verified_at = timezone.now()
                domain.save(update_fields=["verification_status", "verified_at", "updated_at"])
                audit.record(
                    "tenant.domain_attached_by_operator",
                    target=domain,
                    changes={"domain": domain.domain, "tenant": tenant.slug},
                )
        if options["primary"]:
            make_primary(domain)
        state = "verified, primary" if options["primary"] else "verified"
        self.stdout.write(f"{domain.domain} -> {tenant.slug} ({state})")
