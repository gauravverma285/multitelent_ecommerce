import os

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User
from apps.tenancy.models import Tenant
from apps.tenancy.services import create_tenant
from core.tenant_context import platform_context

DEV_TENANTS = (("demo", "Demo Store"), ("other", "Other Store"))


class Command(BaseCommand):
    help = "Seed local development data (refuses to run unless DEBUG=True)."

    def handle(self, *args, **opts):  # type: ignore[no-untyped-def]
        if not settings.DEBUG:
            raise CommandError("seed_dev only runs with DJANGO_DEBUG=True.")
        password = os.environ.get("SEED_PASSWORD", "ChangeMe-dev-123")
        root = settings.PLATFORM_ROOT_DOMAIN

        with platform_context():
            admin_email = "admin@platform.test"
            if not User.objects.filter(email=admin_email).exists():
                os.environ["PLATFORM_ADMIN_PASSWORD"] = password
                call_command("create_platform_admin", email=admin_email)

        for slug, name in DEV_TENANTS:
            if Tenant.objects.filter(slug=slug).exists():
                continue
            create_tenant(
                slug=slug, name=name, owner_email=f"owner@{slug}.test", owner_password=password
            )
        call_command("sync_store_templates")  # built-in store templates (adds missing ones only)
        self.stdout.write(self.style.SUCCESS("Seeded. Dev password: " + password))
        self.stdout.write(f"  console:   http://console.{root}  ({admin_email})")
        for slug, _ in DEV_TENANTS:
            self.stdout.write(
                f"  {slug}: http://{slug}.{root} | http://{slug}.{root}/admin (owner@{slug}.test)"
            )
