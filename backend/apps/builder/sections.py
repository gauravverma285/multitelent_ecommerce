"""Registry of page-builder section types.

Each section type has: unique ``type``, ``version``, typed ``fields`` (its schema), defaults
(derived from the fields), optional child ``blocks``, and ``upgraders`` that migrate content
saved by older versions. Types ship with code releases; Super Admin can disable a type
platform-wide (``SectionTypeState``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from apps.builder.schema import (
    Boolean,
    Color,
    Field,
    Image,
    ListOf,
    MultiSelect,
    Number,
    Select,
    Text,
    Url,
    Video,
)

SPACING = (
    ("none", "None"),
    ("sm", "Small"),
    ("md", "Medium"),
    ("lg", "Large"),
    ("xl", "Extra large"),
)
ALIGN = (("left", "Left"), ("center", "Center"), ("right", "Right"))
DEVICES = (("desktop", "Desktop"), ("tablet", "Tablet"), ("mobile", "Mobile"))
RADIUS = (("none", "None"), ("sm", "Small"), ("md", "Medium"), ("lg", "Large"))
PRODUCT_SOURCES = (
    ("featured", "Featured"),
    ("best_sellers", "Best sellers"),
    ("new_arrivals", "New arrivals"),
)

#: Style shared by every section (background, typography, spacing, borders, visibility).
STYLE_FIELDS: tuple[Field, ...] = (
    Color("background_color", "Background color"),
    Image("background_image", "Background image"),
    Color("text_color", "Text color"),
    Select("padding_top", "Space above", default="md", options=SPACING),
    Select("padding_bottom", "Space below", default="md", options=SPACING),
    Select("align", "Alignment", default="left", options=ALIGN),
    Select(
        "width",
        "Width",
        default="wide",
        options=(("narrow", "Narrow"), ("wide", "Wide"), ("full", "Full width")),
    ),
    Select("radius", "Corner radius", default="none", options=RADIUS),
    Number("border_width", "Border width", default=0, minimum=0, maximum=4),
    Color("border_color", "Border color"),
    Select(
        "heading_size",
        "Heading size",
        default="md",
        options=(("sm", "Small"), ("md", "Medium"), ("lg", "Large"), ("xl", "Extra large")),
    ),
    Select(
        "font",
        "Font",
        default="theme",
        options=(
            ("theme", "Theme font"),
            ("serif", "Serif"),
            ("sans", "Sans-serif"),
            ("mono", "Monospace"),
        ),
    ),
    Select(
        "button_style",
        "Button style",
        default="solid",
        options=(("solid", "Solid"), ("outline", "Outline")),
    ),
    MultiSelect("hide_on", "Hide on", options=DEVICES),
)

#: Overridable per device.
RESPONSIVE_FIELDS: tuple[Field, ...] = (
    Select("padding_top", "Space above", default="md", options=SPACING),
    Select("padding_bottom", "Space below", default="md", options=SPACING),
    Select("align", "Alignment", default="left", options=ALIGN),
)


@dataclass(frozen=True, slots=True)
class BlockType:
    type: str
    label: str
    fields: tuple[Field, ...]


@dataclass(frozen=True, slots=True)
class SectionType:
    type: str
    label: str
    category: str
    version: int
    fields: tuple[Field, ...]
    blocks: tuple[BlockType, ...] = ()
    max_blocks: int = 0
    description: str = ""
    #: {from_version: fn(settings) -> settings for from_version + 1}
    upgraders: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = field(default_factory=dict)

    def describe(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "label": self.label,
            "category": self.category,
            "version": self.version,
            "description": self.description,
            "fields": [f.describe() for f in self.fields],
            "blocks": [
                {"type": b.type, "label": b.label, "fields": [f.describe() for f in b.fields]}
                for b in self.blocks
            ],
            "max_blocks": self.max_blocks,
        }


LINK = (Text("label", "Label", max_length=60), Url("url", "Link"))
BUTTON = (Text("button_label", "Button label", max_length=60), Url("button_url", "Button link"))
#: Phase 7 (v2): product sections read live catalog data. ``category`` is a category address
#: (its sub-categories included); ``products`` hand-picks product addresses, comma-separated.
CATALOG_SOURCE = (
    Text("category", "From category (address, optional)", max_length=120),
    Text("products", "Specific products (addresses, comma-separated)", max_length=1000),
)

PRODUCT_LIST = (
    Text("heading", "Heading", max_length=120),
    Number("limit", "Number of products", default=8, minimum=1, maximum=24),
    Select(
        "columns", "Columns", default="4", options=(("2", "2"), ("3", "3"), ("4", "4"), ("5", "5"))
    ),
    *CATALOG_SOURCE,
)


def _add_catalog_source(settings: dict[str, Any]) -> dict[str, Any]:
    """v1 -> v2: new optional fields start empty, so v1 pages render as before."""
    return {
        **settings,
        "category": settings.get("category", ""),
        "products": settings.get("products", ""),
    }


def _category_grid_v2(settings: dict[str, Any]) -> dict[str, Any]:
    # Existing grids keep their hand-made items.
    return {**settings, "source": settings.get("source", "manual")}


CATALOG_UPGRADE = {1: _add_catalog_source}

_TYPES: tuple[SectionType, ...] = (
    SectionType(
        "announcement_bar",
        "Announcement bar",
        "Header",
        1,
        (
            Text("text", "Message", max_length=200, default="Free shipping on orders over ₹999"),
            *LINK,
        ),
        description="A slim message at the top of the page.",
    ),
    SectionType(
        "header",
        "Header",
        "Header",
        1,
        (
            Image("logo", "Logo"),
            Boolean("show_store_name", "Show store name", default=True),
            ListOf(
                "menu",
                "Menu",
                fields=LINK,
                max_items=10,
                default=[{"label": "Shop", "url": "/"}, {"label": "About", "url": "/pages/about"}],
            ),
            Boolean("show_account", "Show account link", default=True),
            Boolean("show_cart", "Show cart", default=True),
            Boolean("sticky", "Stick to the top when scrolling", default=False),
            # Template 9 (all optional; the defaults render the header as before).
            Boolean("show_search", "Show search", default=False),
            Boolean("show_wishlist", "Show wishlist link", default=False),
            Select(
                "link_style",
                "Account, cart and search links",
                default="text",
                options=(("text", "Words"), ("icons", "Icons")),
            ),
            Select(
                "mobile_menu",
                "Menu on phones",
                default="wrap",
                options=(("wrap", "Show all links"), ("drawer", "Menu button")),
            ),
        ),
    ),
    SectionType(
        "navigation",
        "Navigation",
        "Header",
        1,
        (
            ListOf(
                "items",
                "Links",
                fields=LINK,
                max_items=12,
                default=[{"label": "New in", "url": "/"}],
            ),
            Select(
                "layout",
                "Layout",
                default="inline",
                options=(("inline", "Inline"), ("centered", "Centered")),
            ),
        ),
    ),
    SectionType(
        "hero_banner",
        "Hero banner",
        "Banners",
        1,
        (
            Text("eyebrow", "Small line above the heading", max_length=60),
            Text("heading", "Heading", max_length=120, default="Welcome to our store"),
            Text(
                "subheading",
                "Subheading",
                max_length=300,
                multiline=True,
                default="Discover our latest collection.",
            ),
            Image("image", "Image"),
            Number("overlay", "Image darkening (%)", default=30, minimum=0, maximum=80),
            Select(
                "text_style",
                "Text on image",
                default="light",
                options=(
                    ("light", "Light text, darkened image"),
                    ("dark", "Dark text, lightened image"),
                ),
            ),
            *BUTTON,
            Text("button2_label", "Second button label", max_length=60),
            Url("button2_url", "Second button link"),
            Select(
                "height",
                "Height",
                default="md",
                options=(("sm", "Small"), ("md", "Medium"), ("lg", "Large")),
            ),
            Select(
                "layout",
                "Layout",
                default="overlay",
                options=(("overlay", "Text over the image"), ("split", "Text beside the image")),
            ),
        ),
    ),
    SectionType(
        "image_slider",
        "Image slider",
        "Banners",
        1,
        (
            ListOf(
                "slides",
                "Slides",
                max_items=8,
                fields=(
                    Image("image", "Image"),
                    Text("heading", "Heading", max_length=120),
                    Text("text", "Text", max_length=300, multiline=True),
                    *BUTTON,
                ),
                default=[
                    {
                        "image": "",
                        "heading": "New season",
                        "text": "",
                        "button_label": "Shop now",
                        "button_url": "/",
                    }
                ],
            ),
            Boolean("autoplay", "Autoplay", default=True),
            Number("interval", "Seconds per slide", default=5, minimum=2, maximum=20),
        ),
    ),
    SectionType(
        "category_grid",
        "Category grid",
        "Catalog",
        2,
        (
            Text("heading", "Heading", max_length=120, default="Shop by category"),
            Select(
                "source",
                "Categories",
                default="top_level",
                options=(("top_level", "Your top-level categories"), ("manual", "Chosen below")),
            ),
            ListOf(
                "items",
                "Categories",
                max_items=12,
                fields=(
                    Text("title", "Title", max_length=60),
                    Image("image", "Image"),
                    Url("url", "Link"),
                ),
            ),
            Select("columns", "Columns", default="3", options=(("2", "2"), ("3", "3"), ("4", "4"))),
            Select(
                "style",
                "Card style",
                default="tiles",
                options=(("tiles", "Tiles"), ("circles", "Circles")),
            ),
        ),
        description="Shows your top-level categories, or the ones you choose.",
        upgraders={1: _category_grid_v2},
    ),
    SectionType(
        "featured_products",
        "Featured products",
        "Catalog",
        2,
        PRODUCT_LIST,
        upgraders=CATALOG_UPGRADE,
    ),
    SectionType(
        "best_sellers", "Best sellers", "Catalog", 2, PRODUCT_LIST, upgraders=CATALOG_UPGRADE
    ),
    SectionType(
        "new_arrivals", "New arrivals", "Catalog", 2, PRODUCT_LIST, upgraders=CATALOG_UPGRADE
    ),
    SectionType(
        "promotional_banner",
        "Promotional banner",
        "Banners",
        1,
        (
            Text("heading", "Heading", max_length=120, default="Limited-time offer"),
            Text("text", "Text", max_length=300, multiline=True),
            Image("image", "Image"),
            *BUTTON,
            Select(
                "layout",
                "Image position",
                default="left",
                options=(("left", "Left"), ("right", "Right")),
            ),
        ),
    ),
    SectionType(
        "product_carousel",
        "Product carousel",
        "Catalog",
        2,
        (
            Text("heading", "Heading", max_length=120, default="You may also like"),
            Select("source", "Products", default="featured", options=PRODUCT_SOURCES),
            Number("limit", "Number of products", default=10, minimum=2, maximum=24),
            *CATALOG_SOURCE,
        ),
        upgraders=CATALOG_UPGRADE,
    ),
    SectionType(
        "video",
        "Video",
        "Media",
        1,
        (
            Text("heading", "Heading", max_length=120),
            Video("video", "Video link", help="YouTube, Vimeo, or an https .mp4 file."),
            Text("caption", "Caption", max_length=300),
            Boolean("autoplay", "Autoplay muted", default=False),
        ),
    ),
    SectionType(
        "testimonials",
        "Testimonials",
        "Social proof",
        1,
        (
            Text("heading", "Heading", max_length=120, default="What our customers say"),
            ListOf(
                "items",
                "Testimonials",
                max_items=12,
                fields=(
                    Text("quote", "Quote", max_length=500, multiline=True),
                    Text("author", "Name", max_length=80),
                    Text("role", "Detail", max_length=80),
                    Image("avatar", "Photo"),
                    Number("rating", "Rating", default=5, minimum=1, maximum=5),
                ),
                default=[
                    {
                        "quote": "Great quality and fast delivery.",
                        "author": "Asha",
                        "role": "",
                        "avatar": "",
                        "rating": 5,
                    }
                ],
            ),
        ),
    ),
    SectionType(
        "brand_logos",
        "Brand logos",
        "Social proof",
        1,
        (
            Text("heading", "Heading", max_length=120),
            ListOf(
                "logos",
                "Logos",
                max_items=16,
                fields=(
                    Image("image", "Logo"),
                    Text("name", "Name", max_length=60),
                    Url("url", "Link"),
                ),
            ),
            Boolean("grayscale", "Grayscale", default=True),
        ),
    ),
    SectionType(
        "newsletter",
        "Newsletter",
        "Marketing",
        1,
        (
            Text("heading", "Heading", max_length=120, default="Join our newsletter"),
            Text(
                "text",
                "Text",
                max_length=300,
                multiline=True,
                default="Be first to hear about new arrivals and offers.",
            ),
            Text("placeholder", "Field placeholder", max_length=60, default="Your email"),
            Text("button_label", "Button label", max_length=40, default="Subscribe"),
        ),
    ),
    SectionType(
        "footer",
        "Footer",
        "Footer",
        1,
        (
            ListOf(
                "columns",
                "Link columns",
                max_items=4,
                fields=(
                    Text("title", "Title", max_length=60),
                    ListOf("links", "Links", fields=LINK, max_items=8),
                ),
                default=[
                    {"title": "Help", "links": [{"label": "Contact", "url": "/pages/contact"}]}
                ],
            ),
            ListOf(
                "social",
                "Social links",
                max_items=6,
                fields=(
                    Select(
                        "network",
                        "Network",
                        default="instagram",
                        options=(
                            ("instagram", "Instagram"),
                            ("facebook", "Facebook"),
                            ("x", "X"),
                            ("youtube", "YouTube"),
                            ("linkedin", "LinkedIn"),
                            ("pinterest", "Pinterest"),
                        ),
                    ),
                    Url("url", "Link"),
                ),
            ),
            Text(
                "copyright",
                "Copyright line",
                max_length=200,
                default="© Our store. All rights reserved.",
            ),
        ),
    ),
    SectionType(
        "rich_text",
        "Text",
        "Content",
        1,
        (
            Text("heading", "Heading", max_length=120),
            Text("body", "Text", max_length=5000, multiline=True, default="Tell your story here."),
            *BUTTON,
        ),
    ),
    SectionType(
        "columns",
        "Columns",
        "Layout",
        1,
        (
            Text("heading", "Heading", max_length=120),
            Select("count", "Columns", default="3", options=(("2", "2"), ("3", "3"), ("4", "4"))),
        ),
        blocks=(
            BlockType(
                "text",
                "Text",
                (
                    Text("heading", "Heading", max_length=120),
                    Text("body", "Text", max_length=2000, multiline=True),
                ),
            ),
            BlockType(
                "image",
                "Image",
                (
                    Image("image", "Image"),
                    Text("alt", "Description", max_length=200),
                    Url("url", "Link"),
                ),
            ),
            BlockType("button", "Button", BUTTON),
        ),
        max_blocks=12,
        description="A row of columns holding text, images and buttons (nested blocks).",
    ),
    SectionType(
        "bento_grid",
        "Bento grid",
        "Layout",
        1,
        (
            Text("eyebrow", "Small line above the heading", max_length=60),
            Text("heading", "Heading", max_length=120),
            Text("text", "Text", max_length=300, multiline=True),
        ),
        blocks=(
            BlockType(
                "tile",
                "Tile",
                (
                    Image("image", "Image"),
                    Text("heading", "Heading", max_length=120),
                    Text("text", "Text", max_length=300, multiline=True),
                    Text("label", "Link label", max_length=60),
                    Url("url", "Link"),
                    Select(
                        "size",
                        "Size",
                        default="small",
                        options=(
                            ("small", "Small"),
                            ("wide", "Wide"),
                            ("tall", "Tall"),
                            ("large", "Large"),
                        ),
                    ),
                    Color("background_color", "Background color"),
                    Color("text_color", "Text color"),
                ),
            ),
        ),
        max_blocks=6,
        description="Tiles of different sizes with an image, text and a link.",
    ),
)

SECTION_TYPES: dict[str, SectionType] = {t.type: t for t in _TYPES}
