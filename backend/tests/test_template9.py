"""Template 9 (Cozy Artisan): the template itself, the opt-in builder options it needs, and that
older content keeps validating and rendering as before."""

from __future__ import annotations

from typing import Any

import pytest

from apps.builder.content import clean_page_content, clean_theme
from apps.builder.library import library_templates
from apps.builder.models import Page
from apps.builder.services import validate_template_content
from core.tenant_context import tenant_context

from .conftest import host
from .test_phase4_builder import call, owner
from .test_store_templates import sync

pytestmark = pytest.mark.django_db


def _cozy() -> dict[str, Any]:
    return next(t for t in library_templates() if t["code"] == "cozy-artisan")


def _images(node: Any) -> list[str]:
    """Every value of an ``image`` key anywhere in the content."""
    if isinstance(node, dict):
        found = [v for k, v in node.items() if k in ("image", "background_image")]
        return found + [i for v in node.values() for i in _images(v)]
    if isinstance(node, list):
        return [i for v in node for i in _images(v)]
    return []


def _section(type_: str, settings: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    return {"id": f"s_{type_}", "type": type_, "settings": settings or {}, **extra}


def test_cozy_artisan_is_the_ninth_template_and_ships_no_images() -> None:
    templates = library_templates()
    assert [t["code"] for t in templates].index("cozy-artisan") == 8
    t = _cozy()
    assert t["name"] == "Cozy Artisan · Handmade & Artisan"
    content = validate_template_content(t["content"])
    theme = content["theme"]
    assert (theme["look"], theme["heading_font"], theme["body_font"]) == (
        "artisan",
        "playfair",
        "nunito_sans",
    )
    # Every image slot is blank (no downloaded, stock or placeholder images).
    assert set(_images(content)) == {""}

    home = [s for s in content["pages"][0]["sections"]]
    types = [s["type"] for s in home]
    assert types[:4] == ["announcement_bar", "header", "hero_banner", "category_grid"]
    assert {"bento_grid", "best_sellers", "featured_products", "newsletter"} <= set(types)
    hero = home[2]["settings"]
    assert hero["layout"] == "split" and hero["button2_url"] == "/pages/about"
    cats = home[3]["settings"]
    assert cats["style"] == "circles" and cats["source"] == "top_level"  # the store's own
    header = home[1]["settings"]
    assert header["link_style"] == "icons" and header["mobile_menu"] == "drawer"
    gallery = home[-2]
    assert gallery["type"] == "columns"
    assert sorted(gallery["style"]["hide_on"]) == ["desktop", "mobile", "tablet"]
    about = content["pages"][1]["sections"]
    assert any(s["type"] == "hero_banner" and s["settings"]["layout"] == "split" for s in about)


def test_older_content_gets_the_previous_behaviour_by_default() -> None:
    page = clean_page_content(
        {
            "sections": [
                _section("header", {"menu": [{"label": "Shop", "url": "/search"}]}),
                _section("hero_banner", {"heading": "Hi"}),
                _section("category_grid", {"heading": "Cats"}),
            ]
        }
    )
    header, hero, cats = (s["settings"] for s in page["sections"])
    assert (header["link_style"], header["mobile_menu"]) == ("text", "wrap")
    assert header["show_search"] is False and header["show_wishlist"] is False
    assert (hero["layout"], hero["eyebrow"], hero["button2_label"]) == ("overlay", "", "")
    assert cats["style"] == "tiles"
    theme = clean_theme({"primary": "#111111"})
    assert theme["look"] == "classic"


def test_theme_rejects_unknown_looks_and_fonts() -> None:
    from apps.builder.content import ContentError

    assert clean_theme({"body_font": "nunito_sans"})["body_font"] == "nunito_sans"
    for bad in ({"look": "glitter"}, {"heading_font": "comic-sans"}):
        with pytest.raises(ContentError):
            clean_theme(bad)


def _tile(**settings: Any) -> dict[str, Any]:
    return {"id": "b_1", "type": "tile", "settings": settings}


def test_bento_grid_validates_its_tiles() -> None:
    ok = clean_page_content(
        {"sections": [_section("bento_grid", {"heading": "Explore"}, blocks=[_tile(size="large")])]}
    )
    tile = ok["sections"][0]["blocks"][0]["settings"]
    assert tile["size"] == "large" and tile["image"] == "" and tile["url"] == ""

    from apps.builder.content import ContentError

    bad_cases = [
        [_tile(size="huge")],
        [_tile(url="javascript:alert(1)")],
        [_tile(background_color="red")],
        [{"id": f"b_{i}", "type": "tile", "settings": {}} for i in range(7)],  # max 6
        [{"id": "b_x", "type": "text", "settings": {}}],  # tiles only
    ]
    for blocks in bad_cases:
        with pytest.raises(ContentError):
            clean_page_content({"sections": [_section("bento_grid", {}, blocks=blocks)]})


def test_applying_and_publishing_carries_the_look_to_the_bootstrap(
    client, tenant_a, tenant_b
) -> None:
    sync()
    staff = owner(client)
    listed = [t["code"] for t in call(client, "get", "/templates", staff).json()]
    assert listed.index("cozy-artisan") == 8
    assert (
        call(client, "post", "/templates/apply", staff, {"code": "cozy-artisan"}).status_code == 200
    )
    assert call(client, "post", "/theme/publish", staff).status_code in (200, 204)
    with tenant_context(tenant_a.tenant):
        home = Page.objects.get(slug="home")
        assert home.source_template == "cozy-artisan"
    page_id = str(home.pk)
    assert call(client, "post", f"/pages/{page_id}/publish", staff).status_code == 200

    branding = client.get("/api/v1/store/bootstrap", HTTP_HOST=host("alpha")).json()["branding"]
    assert branding["look"] == "artisan"
    assert (branding["heading_font"], branding["body_font"]) == ("playfair", "nunito_sans")
    assert (branding["background_color"], branding["primary_color"]) == ("#fbf7f2", "#6b2d16")
    published = client.get("/api/v1/store/pages/home", HTTP_HOST=host("alpha")).json()
    assert any(s["type"] == "bento_grid" for s in published["content"]["sections"])

    # The other store is untouched: defaults, classic look.
    other = client.get("/api/v1/store/bootstrap", HTTP_HOST=host("bravo")).json()["branding"]
    assert other["look"] == "classic" and other["primary_color"] == "#111827"
    assert client.get("/api/v1/store/pages/home", HTTP_HOST=host("bravo")).status_code == 404
