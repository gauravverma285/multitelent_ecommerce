"""A complete example template (theme + home + about) built from section defaults."""

from __future__ import annotations

from typing import Any

from apps.builder.content import default_theme, new_section


def _section(
    type_: str,
    settings: dict[str, Any] | None = None,
    style: dict[str, Any] | None = None,
    blocks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    s = new_section(type_)
    s["settings"].update(settings or {})
    s["style"].update(style or {})
    if blocks:
        s["blocks"] = blocks
    return s


def starter_template_content() -> dict[str, Any]:
    home = [
        _section(
            "announcement_bar",
            {"text": "Free shipping on orders over ₹999", "label": "Shop now", "url": "/"},
            {
                "background_color": "#111827",
                "text_color": "#ffffff",
                "padding_top": "sm",
                "padding_bottom": "sm",
                "align": "center",
            },
        ),
        _section("header"),
        _section(
            "hero_banner",
            {
                "heading": "New season, new favourites",
                "button_label": "Shop the collection",
                "button_url": "/",
            },
            {"align": "center", "padding_top": "xl", "padding_bottom": "xl"},
        ),
        _section(
            "category_grid",
            {
                "items": [
                    {"title": "Women", "image": "", "url": "/"},
                    {"title": "Men", "image": "", "url": "/"},
                    {"title": "Accessories", "image": "", "url": "/"},
                ]
            },
        ),
        _section("featured_products", {"heading": "Featured"}),
        _section(
            "promotional_banner",
            {
                "heading": "Up to 30% off",
                "text": "This week only.",
                "button_label": "See offers",
                "button_url": "/",
            },
        ),
        _section("new_arrivals", {"heading": "New arrivals"}),
        _section("testimonials"),
        _section("brand_logos", {"heading": "As seen in"}),
        _section("newsletter", style={"background_color": "#f4f4f5", "align": "center"}),
        _section("footer"),
    ]
    about = [
        _section("header"),
        _section(
            "rich_text",
            {
                "heading": "About us",
                "body": "We started with a simple idea: great products, honest prices.",
            },
        ),
        _section(
            "columns",
            {"heading": "Why shop with us", "count": "3"},
            blocks=[
                {
                    "id": "",
                    "type": "text",
                    "settings": {
                        "heading": "Quality",
                        "body": "Every item is checked before it ships.",
                    },
                },
                {
                    "id": "",
                    "type": "text",
                    "settings": {
                        "heading": "Fast delivery",
                        "body": "Most orders arrive in 2 to 4 days.",
                    },
                },
                {
                    "id": "",
                    "type": "text",
                    "settings": {
                        "heading": "Easy returns",
                        "body": "Changed your mind? Return within 30 days.",
                    },
                },
            ],
        ),
        _section("footer"),
    ]
    from apps.builder.content import new_id

    for page in (home, about):
        for section in page:
            for block in section["blocks"]:
                block["id"] = block["id"] or new_id("b")
    return {
        "theme": default_theme(),
        "pages": [
            {"slug": "home", "title": "Home", "is_home": True, "sections": home},
            {"slug": "about", "title": "About us", "is_home": False, "sections": about},
        ],
    }
