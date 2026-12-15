"""Page-builder services: drafts, publishing, scheduling, versions, theme, media, templates."""

from __future__ import annotations

import io
from datetime import datetime
from typing import Any

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone
from PIL import Image, UnidentifiedImageError

from apps.accounts.models import User
from apps.audit import services as audit
from apps.builder.content import (
    ContentError,
    clean_page_content,
    clean_theme,
    new_section,
    with_fresh_ids,
)
from apps.builder.models import (
    MediaAsset,
    NewsletterSubscription,
    Page,
    PageVersion,
    SectionTypeState,
    Template,
    Theme,
)
from apps.tenancy.models import Tenant
from core.tenant_context import rls_bypass, tenant_context


class BuilderError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail
        self.status = status
        self.fields = fields or {}


RESERVED_SLUGS = {
    "home",
    "admin",
    "api",
    "account",
    "login",
    "register",
    "cart",
    "checkout",
    "media",
}


def disabled_section_types() -> frozenset[str]:
    return frozenset(
        SectionTypeState.objects.filter(is_enabled=False).values_list("type", flat=True)
    )


def _validated(content: Any) -> dict[str, Any]:
    try:
        return clean_page_content(content, disabled_types=disabled_section_types())
    except ContentError as exc:
        raise BuilderError(
            "invalid_content", "The page content is invalid.", 400, exc.errors
        ) from exc


def _next_number(page: Page) -> int:
    return (page.versions.aggregate(n=Max("number"))["n"] or 0) + 1


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@transaction.atomic
def create_page(actor: User, *, title: str, slug: str, is_home: bool = False) -> Page:
    slug = "home" if is_home else slug
    if not is_home and slug in RESERVED_SLUGS:
        raise BuilderError("reserved_slug", "This address is reserved.", 400, {"slug": "Reserved."})
    sections = [new_section("header"), new_section("rich_text"), new_section("footer")]
    page = Page(
        title=title,
        slug=slug,
        is_home=is_home,
        draft_content={"sections": sections},
        draft_updated_by_id=actor.pk,
    )
    try:
        with transaction.atomic():
            page.save()
    except IntegrityError as exc:
        raise BuilderError(
            "slug_taken", "A page with this address already exists.", 409, {"slug": "Taken."}
        ) from exc
    audit.record("builder.page_created", actor=actor, target=page, changes={"slug": page.slug})
    return page


@transaction.atomic
def save_draft(actor: User, page: Page, content: Any, *, revision: int) -> Page:
    page = Page.objects.select_for_update().get(pk=page.pk)
    if revision != page.draft_revision:
        raise BuilderError(
            "draft_conflict",
            "This page was changed elsewhere. Reload to get the latest version.",
            409,
        )
    page.draft_content = _validated(content)
    page.draft_revision += 1
    page.draft_updated_by_id = actor.pk
    page.save(
        update_fields=["draft_content", "draft_revision", "draft_updated_by_id", "updated_at"]
    )
    return page


def update_page_meta(actor: User, page: Page, data: dict[str, Any]) -> Page:
    for field in ("title", "seo_title", "seo_description"):
        if field in data:
            setattr(page, field, data[field])
    if "slug" in data and not page.is_home and data["slug"] != page.slug:
        if data["slug"] in RESERVED_SLUGS:
            raise BuilderError(
                "reserved_slug", "This address is reserved.", 400, {"slug": "Reserved."}
            )
        page.slug = data["slug"]
    try:
        with transaction.atomic():
            page.save()
    except IntegrityError as exc:
        raise BuilderError(
            "slug_taken", "A page with this address already exists.", 409, {"slug": "Taken."}
        ) from exc
    audit.record("builder.page_updated", actor=actor, target=page, changes=data)
    return page


@transaction.atomic
def publish(actor: User, page: Page, *, note: str = "") -> PageVersion:
    page = Page.objects.select_for_update().get(pk=page.pk)
    content = _validated(page.draft_content)  # re-validate: section types may have been disabled
    version = PageVersion.objects.create(
        page=page,
        number=_next_number(page),
        kind=PageVersion.Kind.PUBLISHED,
        content=content,
        note=note,
        created_by_id=actor.pk,
        published_at=timezone.now(),
    )
    page.published_version = version
    page.save(update_fields=["published_version", "updated_at"])
    audit.record(
        "builder.page_published", actor=actor, target=page, changes={"version": version.number}
    )
    return version


@transaction.atomic
def schedule(actor: User, page: Page, *, at: datetime, note: str = "") -> PageVersion:
    if at <= timezone.now():
        raise BuilderError(
            "schedule_in_past", "Choose a time in the future.", 400, {"publish_at": "In the past."}
        )
    page = Page.objects.select_for_update().get(pk=page.pk)
    version = PageVersion.objects.create(
        page=page,
        number=_next_number(page),
        kind=PageVersion.Kind.SCHEDULED,
        content=_validated(page.draft_content),
        note=note,
        created_by_id=actor.pk,
        scheduled_for=at,
    )
    audit.record(
        "builder.page_scheduled",
        actor=actor,
        target=page,
        changes={"version": version.number, "at": at.isoformat()},
    )
    return version


def cancel_schedule(actor: User, version: PageVersion) -> PageVersion:
    if version.kind != PageVersion.Kind.SCHEDULED:
        raise BuilderError("not_scheduled", "This version is not scheduled.", 409)
    version.kind = PageVersion.Kind.CANCELLED
    version.save(update_fields=["kind", "updated_at"])
    audit.record(
        "builder.schedule_cancelled",
        actor=actor,
        target=version.page,
        changes={"version": version.number},
    )
    return version


def publish_due(now: datetime | None = None) -> int:
    """Publish scheduled versions whose time has come (all tenants). Returns the count."""
    now = now or timezone.now()
    count = 0
    with rls_bypass():
        due = list(
            PageVersion.objects.select_related("page")
            .filter(kind=PageVersion.Kind.SCHEDULED, scheduled_for__lte=now)
            .order_by("scheduled_for")
        )
        for version in due:
            with transaction.atomic():
                version.kind = PageVersion.Kind.PUBLISHED
                version.published_at = now
                version.save(update_fields=["kind", "published_at", "updated_at"])
                page = version.page
                page.published_version = version
                page.save(update_fields=["published_version", "updated_at"])
                audit.record(
                    "builder.page_published",
                    target=page,
                    changes={"version": version.number, "scheduled": True},
                )
            count += 1
    return count


@transaction.atomic
def restore(actor: User, page: Page, version: PageVersion) -> Page:
    page = Page.objects.select_for_update().get(pk=page.pk)
    page.draft_content = _validated(version.content)
    page.draft_revision += 1
    page.draft_updated_by_id = actor.pk
    page.save(
        update_fields=["draft_content", "draft_revision", "draft_updated_by_id", "updated_at"]
    )
    audit.record(
        "builder.version_restored", actor=actor, target=page, changes={"version": version.number}
    )
    return page


def unpublish(actor: User, page: Page) -> Page:
    page.published_version = None
    page.save(update_fields=["published_version", "updated_at"])
    audit.record("builder.page_unpublished", actor=actor, target=page)
    return page


@transaction.atomic
def duplicate(actor: User, page: Page) -> Page:
    base = f"{page.slug}-copy" if not page.is_home else "home-copy"
    slug, n = base, 2
    while Page.objects.filter(slug=slug).exists():
        slug, n = f"{base}-{n}", n + 1
    copy = Page.objects.create(
        title=f"{page.title} (copy)",
        slug=slug,
        draft_content=with_fresh_ids(page.draft_content),
        seo_title=page.seo_title,
        seo_description=page.seo_description,
        draft_updated_by_id=actor.pk,
    )
    audit.record("builder.page_duplicated", actor=actor, target=copy, changes={"from": page.slug})
    return copy


# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------
def get_theme() -> Theme:
    theme, _ = Theme.objects.get_or_create()
    return theme


def save_theme_draft(actor: User, data: Any) -> Theme:
    try:
        cleaned = clean_theme(data)
    except ContentError as exc:
        raise BuilderError("invalid_theme", "The theme is invalid.", 400, exc.errors) from exc
    theme = get_theme()
    theme.draft = cleaned
    theme.save(update_fields=["draft", "updated_at"])
    return theme


def publish_theme(actor: User) -> Theme:
    theme = get_theme()
    theme.published = clean_theme(theme.draft)
    theme.published_at = timezone.now()
    theme.save(update_fields=["published", "published_at", "updated_at"])
    audit.record("builder.theme_published", actor=actor, target=theme)
    return theme


# ---------------------------------------------------------------------------
# Media
# ---------------------------------------------------------------------------
_FORMATS = {
    "JPEG": ("image/jpeg", ".jpg"),
    "PNG": ("image/png", ".png"),
    "WEBP": ("image/webp", ".webp"),
    "GIF": ("image/gif", ".gif"),
}
MAX_DIMENSION = 6000


def _queue_variants(asset: MediaAsset) -> None:
    from apps.builder.tasks import build_image_variants

    payload = {"tenant_id": str(asset.tenant_id), "asset_id": str(asset.pk)}
    transaction.on_commit(lambda: build_image_variants.delay(**payload))


def upload_image(actor: User, upload: Any) -> MediaAsset:
    """Validate and re-encode an uploaded image (drops metadata and any trailing payload)."""
    if upload.size > settings.MEDIA_MAX_BYTES:
        raise BuilderError("too_large", "Images can be at most 5 MB.", 400, {"file": "Too large."})
    data = upload.read()
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        img = Image.open(io.BytesIO(data))
        fmt = img.format
    except Image.DecompressionBombError as exc:
        # The header claims far more pixels than any real photo (a "decompression bomb").
        raise BuilderError(
            "too_large",
            f"Images can be at most {MAX_DIMENSION}px wide or tall.",
            400,
            {"file": "Too large."},
        ) from exc
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise BuilderError(
            "not_an_image", "Upload a JPEG, PNG, WebP or GIF image.", 400, {"file": "Not an image."}
        ) from exc
    if fmt not in _FORMATS:
        raise BuilderError(
            "unsupported_format",
            "Upload a JPEG, PNG, WebP or GIF image.",
            400,
            {"file": "Unsupported format."},
        )
    if img.width > MAX_DIMENSION or img.height > MAX_DIMENSION:
        raise BuilderError(
            "too_large",
            f"Images can be at most {MAX_DIMENSION}px wide or tall.",
            400,
            {"file": "Too large."},
        )
    content_type, ext = _FORMATS[fmt]
    out = io.BytesIO()
    if fmt == "JPEG":
        img.convert("RGB").save(out, "JPEG", quality=88, optimize=True)
    else:
        img.save(out, fmt)
    name = (upload.name or "image").rsplit(".", 1)[0][:200] + ext
    asset = MediaAsset(
        original_name=(upload.name or "image")[:255],
        content_type=content_type,
        size=out.tell(),
        width=img.width,
        height=img.height,
        created_by_id=actor.pk,
    )
    asset.file.save(name, ContentFile(out.getvalue()), save=False)
    asset.save()
    _queue_variants(asset)
    audit.record(
        "builder.media_uploaded", actor=actor, target=asset, changes={"name": asset.original_name}
    )
    return asset


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------
def validate_template_content(content: Any) -> dict[str, Any]:
    if not isinstance(content, dict) or set(content) - {"theme", "pages"}:
        raise BuilderError(
            "invalid_template", "Template content must have 'theme' and 'pages'.", 400
        )
    errors: dict[str, str] = {}
    theme: dict[str, Any] = {}
    try:
        theme = clean_theme(content.get("theme"))
    except ContentError as exc:
        errors.update(exc.errors)
    pages = []
    homes = 0
    for i, p in enumerate(content.get("pages") or []):
        if not isinstance(p, dict) or set(p) - {"slug", "title", "is_home", "sections"}:
            errors[f"pages[{i}]"] = "Invalid page."
            continue
        homes += bool(p.get("is_home"))
        try:
            body = clean_page_content({"sections": p.get("sections") or []})
        except ContentError as exc:
            errors.update({f"pages[{i}].{k}": v for k, v in exc.errors.items()})
            continue
        pages.append(
            {
                "slug": str(p.get("slug") or "home")[:80],
                "title": str(p.get("title") or "Page")[:150],
                "is_home": bool(p.get("is_home")),
                "sections": body["sections"],
            }
        )
    if homes != 1:
        errors["pages"] = "A template needs exactly one home page."
    if errors:
        raise BuilderError("invalid_template", "The template content is invalid.", 400, errors)
    return {"theme": theme, "pages": pages}


@transaction.atomic
def apply_template(actor: User, tenant: Tenant, template: Template) -> list[Page]:
    """Copy a published template into the store's DRAFTS (published pages are untouched).

    Existing drafts that get replaced are saved as 'backup' versions so nothing is lost.
    Later template updates never change the store: applying is always explicit.
    """
    if not template.is_published:
        raise BuilderError("not_found", "Template not found.", 404)
    content = template.content
    pages: list[Page] = []
    with tenant_context(tenant):
        for spec in content["pages"]:
            fresh = with_fresh_ids({"sections": spec["sections"]})
            page = (
                Page.objects.filter(is_home=True).first()
                if spec["is_home"]
                else Page.objects.filter(slug=spec["slug"]).first()
            )
            if page is None:
                page = Page(
                    slug="home" if spec["is_home"] else spec["slug"],
                    title=spec["title"],
                    is_home=spec["is_home"],
                    draft_content=fresh,
                )
            else:
                PageVersion.objects.create(
                    page=page,
                    number=_next_number(page),
                    kind=PageVersion.Kind.BACKUP,
                    content=page.draft_content,
                    note=f"Draft before applying template {template.code}",
                    created_by_id=actor.pk,
                )
                page.draft_content = fresh
                page.draft_revision += 1
            page.source_template = template.code
            page.source_template_version = template.version
            page.draft_updated_by_id = actor.pk
            page.save()
            pages.append(page)
        theme = get_theme()
        theme.draft = dict(content["theme"])
        theme.save(update_fields=["draft", "updated_at"])
        audit.record(
            "builder.template_applied",
            actor=actor,
            target_type="builder.template",
            target_id=template.code,
            changes={"version": template.version},
        )
    return pages


# ---------------------------------------------------------------------------
# Newsletter
# ---------------------------------------------------------------------------
def subscribe(email: str) -> None:
    """Idempotent and silent about existing subscriptions (no enumeration)."""
    try:
        with transaction.atomic():
            NewsletterSubscription.objects.create(email=email.strip().lower())
    except IntegrityError:
        pass
