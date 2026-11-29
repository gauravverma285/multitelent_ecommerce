from django.core.management.base import BaseCommand

from apps.modules.services import sync_modules
from apps.rbac.services import sync_permissions


class Command(BaseCommand):
    help = "Sync the permission and module catalogs from code (also runs after migrate)."

    def handle(self, *args, **opts):  # type: ignore[no-untyped-def]
        sync_modules()
        result = sync_permissions()
        self.stdout.write(self.style.SUCCESS(f"Catalogs synced: permissions {result}"))
