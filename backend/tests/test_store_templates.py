"""Built-in store templates: library validity, sync command, gallery API, apply, hero text style."""

from __future__ import annotations

from io import StringIO

import pytest
from django.core.management import call_command

from apps.builder.library import SPECS, library_templates
from apps.builder.models import Page, Template
from apps.builder.services import validate_template_content
from core.tenant_context import platform_context, tenant_context

from .test_phase4_builder import call, owner

pytestmark = pytest.mark.django_db
CODES = [s["code"] for s in SPECS]


def sync(*args: str) -> str:
    out = StringIO()
    call_command("sync_store_templates", *args, stdout=out)
    return out.getvalue()


def test_every_library_template_is_valid_and_complete() -> None:
    assert len(library_templates()) == 9
    for t in library_templates():
        content = validate_template_content(t["content"])  # raises on any invalid section
        slugs = [p["slug"] for p in content["pages"]]
        assert slugs == ["home", "about", "contact", "faq"]
        home = content["pages"][0]["sections"]
        types = [s["type"] for s in home]
        assert types[0] == "announcement_bar" and types[1] == "header" and types[-1] == "footer"
        assert {"category_grid", "featured_products", "testimonials", "newsletter"} <= set(types)
        assert t["preview_image"] == f"/templates/{t['code']}/preview.jpg"
        images = [
            s["settings"].get("image")
            for p in content["pages"]
            for s in p["sections"]
            if s["settings"].get("image")
        ]
        # Artwork, when a template ships any, lives in its own folder. Cozy Artisan ships none:
        # its image slots stay blank for the store's own photos.
        assert all(i.startswith(f"/templates/{t['code']}/") for i in images)
        assert bool(images) == (t["code"] != "cozy-artisan")


def test_sync_adds_once_and_update_refreshes() -> None:
    assert "9 added" in sync()
    assert "0 added, 0 updated, 9 kept" in sync()  # never overwrites edits by default
    with platform_context():
        t = Template.objects.get(code="fashion")
        t.description = "Edited in the console"
        t.save()
    sync()
    with platform_context():
        assert Template.objects.get(code="fashion").description == "Edited in the console"
    assert "9 updated" in sync("--update")
    with platform_context():
        t = Template.objects.get(code="fashion")
        assert t.version == 2 and t.is_published and t.description.startswith("Bold")


def test_gallery_lists_built_ins_first_previews_and_applies(client, tenant_a) -> None:
    staff = owner(client)
    sync()
    with platform_context():
        Template.objects.create(
            code="aaa-custom",
            name="Aaa custom",
            content={"theme": {}, "pages": []},
            is_published=True,
        )
    listed = call(client, "get", "/templates", staff).json()
    assert [t["code"] for t in listed][:9] == CODES and listed[9]["code"] == "aaa-custom"

    detail = call(client, "get", "/templates/beauty", staff).json()
    assert detail["content"]["theme"]["heading_font"] == "playfair"
    assert len(detail["content"]["pages"]) == 4
    assert call(client, "get", "/templates/nope", staff).status_code == 404

    r = call(client, "post", "/templates/apply", staff, {"code": "bakery"})
    assert r.status_code == 200, r.json()
    with tenant_context(tenant_a.tenant):
        pages = {p.slug: p for p in Page.objects.all()}
        assert {"home", "about", "contact", "faq"} <= set(pages)
        assert pages["home"].source_template == "bakery"
        assert pages["home"].published_version_id is None  # nothing goes live until published
        hero = next(
            s for s in pages["home"].draft_content["sections"] if s["type"] == "hero_banner"
        )
        assert hero["settings"]["text_style"] == "dark"
        assert hero["settings"]["image"] == "/templates/bakery/hero.jpg"


def test_console_preview_image_accepts_paths_and_https_only(client, platform_admin) -> None:
    from .conftest import bearer, host, login

    token = login(
        client, prefix="/api/v1/platform", host_name=host("console"), email=platform_admin.email
    ).json()["access_token"]
    sync()
    with platform_context():
        tid = Template.objects.get(code="minimal").pk

    def patch(value: str) -> int:
        return client.patch(
            f"/api/v1/platform/templates/{tid}",
            {"preview_image": value},
            format="json",
            HTTP_HOST=host("console"),
            **bearer(token),
        ).status_code

    assert patch("/templates/minimal/preview.jpg") == 200
    assert patch("https://cdn.example.com/p.jpg") == 200
    assert patch("javascript:alert(1)") == 400
    assert patch("http://insecure.example.com/p.jpg") == 400


def test_hero_text_style_is_validated(client, tenant_a) -> None:
    from apps.builder.content import ContentError, clean_page_content, new_section

    hero = new_section("hero_banner")
    assert clean_page_content({"sections": [hero]})["sections"][0]["settings"]["text_style"] == (
        "light"
    )  # default keeps existing pages unchanged
    hero["settings"]["text_style"] = "neon"
    with pytest.raises(ContentError):
        clean_page_content({"sections": [hero]})
