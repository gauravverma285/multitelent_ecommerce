"""Page builder storage.

Tenant-owned (RLS): Page, PageVersion, Theme, MediaAsset, NewsletterSubscription.
Platform-owned: Template, SectionTypeState.

A page has one mutable draft and a pointer to an immutable published PageVersion.
Publishing snapshots the draft; restoring copies a version back into the draft.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from apps.builder.content import default_theme
from core.models import TenantOwnedModel, TimeStampedModel, UUIDModel
from core.storage import tenant_upload_path


def empty_content() -> dict:
    return {"sections": []}


class Page(TenantOwnedModel):
    slug = models.SlugField(max_length=80)
    title = models.CharField(max_length=150)
    is_home = models.BooleanField(default=False)
    seo_title = models.CharField(max_length=70, blank=True)
    seo_description = models.CharField(max_length=160, blank=True)
    draft_content = models.JSONField(default=empty_content)
    # Optimistic concurrency: clients send the revision they edited; stale saves are refused.
    draft_revision = models.PositiveIntegerField(default=1)
    draft_updated_by_id = models.UUIDField(null=True, blank=True)
    published_version = models.ForeignKey(
        "PageVersion", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    source_template = models.CharField(max_length=60, blank=True)
    source_template_version = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        db_table = "builder_page"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "slug"], name="uniq_page_slug_per_tenant"),
            models.UniqueConstraint(
                fields=["tenant"], condition=Q(is_home=True), name="one_home_page_per_tenant"
            ),
        ]

    def __str__(self) -> str:
        return self.slug


class PageVersion(TenantOwnedModel):
    class Kind(models.TextChoices):
        PUBLISHED = "published", "Published"
        SCHEDULED = "scheduled", "Scheduled"
        CANCELLED = "cancelled", "Cancelled schedule"
        BACKUP = "backup", "Draft backup"

    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    kind = models.CharField(max_length=10, choices=Kind.choices)
    content = models.JSONField()
    note = models.CharField(max_length=200, blank=True)
    created_by_id = models.UUIDField(null=True, blank=True)
    scheduled_for = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "builder_page_version"
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["page", "number"], name="uniq_page_version_number"),
            models.CheckConstraint(
                condition=~Q(kind="scheduled") | Q(scheduled_for__isnull=False),
                name="scheduled_version_has_time",
            ),
        ]
        indexes = [models.Index(fields=["kind", "scheduled_for"])]


class Theme(TenantOwnedModel):
    draft = models.JSONField(default=default_theme)
    published = models.JSONField(default=default_theme)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "builder_theme"
        constraints = [models.UniqueConstraint(fields=["tenant"], name="one_theme_per_tenant")]


def _media_storage():  # type: ignore[no-untyped-def]
    from django.core.files.storage import storages

    return storages["media"]


def _media_path(instance: MediaAsset, filename: str) -> str:
    return tenant_upload_path("media", filename, tenant_id=instance.tenant_id)


class MediaAsset(TenantOwnedModel):
    file = models.FileField(upload_to=_media_path, storage=_media_storage, max_length=300)
    original_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=50)
    size = models.PositiveIntegerField()
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    created_by_id = models.UUIDField(null=True, blank=True)
    # Widths of the WebP copies made after upload (apps.builder.images). None = not built yet;
    # [] = built, none needed (the image is narrower than the smallest copy, or animated).
    variant_widths = models.JSONField(null=True, blank=True, default=None)

    class Meta:
        db_table = "builder_media_asset"
        ordering = ["-created_at"]


class NewsletterSubscription(TenantOwnedModel):
    email = models.EmailField(max_length=254)

    class Meta:
        db_table = "builder_newsletter_subscription"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "email"], name="uniq_newsletter_email")
        ]


class Template(UUIDModel, TimeStampedModel):
    """Platform template: a theme plus a set of pages. Applying copies it into a store."""

    code = models.SlugField(max_length=60, unique=True)
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=500, blank=True)
    # Same-origin path (built-in templates: "/templates/<code>/preview.jpg") or https URL.
    preview_image = models.CharField(max_length=500, blank=True)
    version = models.PositiveIntegerField(default=1)
    is_published = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)
    # {"theme": {...}, "pages": [{"slug", "title", "is_home", "sections": [...]}]}
    content = models.JSONField()

    class Meta:
        db_table = "builder_template"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.code


class SectionTypeState(UUIDModel, TimeStampedModel):
    """Platform-wide availability switch for a code-defined section type."""

    type = models.CharField(max_length=60, unique=True)
    is_enabled = models.BooleanField(default=True)

    class Meta:
        db_table = "builder_section_type_state"
