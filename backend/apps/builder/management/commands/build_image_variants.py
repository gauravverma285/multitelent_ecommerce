"""Build the smaller WebP copies of uploaded images (backfill for uploads made before Phase 16).

    python manage.py build_image_variants [--store <slug>] [--force]

Idempotent: images that already have their copies are skipped unless ``--force`` is given.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.builder.images import build_variants
from apps.builder.models import MediaAsset
from apps.tenancy.models import Tenant
from core.tenant_context import tenant_context


class Command(BaseCommand):
    help = "Build smaller WebP copies of uploaded images (all stores, or one)."

    def add_arguments(self, parser):  # type: ignore[no-untyped-def]
        parser.add_argument("--store", help="Store slug; default: every store.")
        parser.add_argument("--force", action="store_true", help="Rebuild existing copies too.")

    def handle(self, *args, **options):  # type: ignore[no-untyped-def]
        tenants = Tenant.objects.order_by("slug")
        if options["store"]:
            tenants = tenants.filter(slug=options["store"])
            if not tenants.exists():
                raise CommandError(f"No store with slug {options['store']!r}.")
        built = skipped = failed = 0
        for tenant in tenants:
            with tenant_context(tenant):
                ids = list(MediaAsset.objects.order_by("pk").values_list("pk", flat=True))
            for pk in ids:
                with tenant_context(tenant):
                    asset = MediaAsset.objects.filter(pk=pk).first()
                    if asset is None:
                        continue
                    if asset.variant_widths is not None and not options["force"]:
                        skipped += 1
                        continue
                    try:
                        build_variants(asset, force=options["force"])
                        built += 1
                    except (OSError, ValueError) as exc:
                        failed += 1
                        self.stderr.write(f"{tenant.slug}: image {pk} not resized ({exc}).")
        self.stdout.write(f"Built {built}, already done {skipped}, failed {failed}.")
