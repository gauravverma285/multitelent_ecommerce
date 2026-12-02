"""Publish the built-in store templates (apps.builder.library) to the platform template list.

Default: only ADDS templates that do not exist yet, so edits made in the console are never
overwritten. ``--update`` refreshes existing built-in templates from code (version + 1).
Stores are never changed: a template only reaches a store when its owner applies it.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.builder.library import library_templates
from apps.builder.models import Template
from apps.builder.services import validate_template_content
from core.tenant_context import platform_context


class Command(BaseCommand):
    help = "Add (or with --update, refresh) the built-in store templates."

    def add_arguments(self, parser):  # type: ignore[no-untyped-def]
        parser.add_argument("--update", action="store_true", help="Refresh existing ones too.")

    @transaction.atomic
    def handle(self, *args, **opts):  # type: ignore[no-untyped-def]
        created = updated = skipped = 0
        with platform_context():
            for spec in library_templates():
                content = validate_template_content(spec["content"])
                tpl = Template.objects.filter(code=spec["code"]).first()
                if tpl is None:
                    Template.objects.create(
                        code=spec["code"],
                        name=spec["name"],
                        description=spec["description"],
                        preview_image=spec["preview_image"],
                        content=content,
                        is_published=True,
                        published_at=timezone.now(),
                    )
                    created += 1
                elif opts["update"]:
                    tpl.name, tpl.description = spec["name"], spec["description"]
                    tpl.preview_image, tpl.content = spec["preview_image"], content
                    tpl.version += 1
                    tpl.is_published, tpl.published_at = True, timezone.now()
                    tpl.save()
                    updated += 1
                else:
                    skipped += 1
        self.stdout.write(
            self.style.SUCCESS(
                f"Store templates: {created} added, {updated} updated, {skipped} kept as they are."
            )
        )
