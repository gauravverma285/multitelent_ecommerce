import getpass
import os

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.tenancy.services import create_tenant


class Command(BaseCommand):
    help = "Create a tenant with its primary subdomain, default modules and an Owner account."

    def add_arguments(self, parser):  # type: ignore[no-untyped-def]
        parser.add_argument("--slug", required=True)
        parser.add_argument("--name", required=True)
        parser.add_argument("--owner-email", required=True)
        parser.add_argument(
            "--owner-password-env",
            default="TENANT_OWNER_PASSWORD",
            help="Environment variable holding the owner password (prompted if unset).",
        )
        parser.add_argument("--pending", action="store_true", help="Create without activating.")

    def handle(self, *args, **opts):  # type: ignore[no-untyped-def]
        password = os.environ.get(opts["owner_password_env"]) or getpass.getpass("Owner password: ")
        try:
            result = create_tenant(
                slug=opts["slug"],
                name=opts["name"],
                owner_email=opts["owner_email"],
                owner_password=password,
                activate=not opts["pending"],
            )
        except ValidationError as exc:
            raise CommandError(exc.messages) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Tenant '{result.tenant.slug}' created at {result.primary_domain.domain} "
                f"(owner {result.owner.email})."
            )
        )
