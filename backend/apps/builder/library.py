"""Built-in store templates (9 business styles), published to the platform template list by
``manage.py sync_store_templates``.

Every template = theme + Home, About, Contact and FAQ pages, built from the regular section
types, so stores edit them like any other page. Artwork is original vector art served by the
storefront from ``/templates/<code>/`` (see web/apps/storefront/scripts/generate-template-art.py).
Catalog sections (featured, best sellers, new arrivals) fill from the store's own products and
stay hidden on the live site until the store has some.
"""

from __future__ import annotations

from typing import Any

from apps.builder.content import new_id, new_section

ART = "/templates/{code}/{name}.jpg"


def _s(
    type_: str,
    settings: dict[str, Any] | None = None,
    style: dict[str, Any] | None = None,
    blocks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    s = new_section(type_)
    s["settings"].update(settings or {})
    s["style"].update(style or {})
    s["blocks"] = [{"id": new_id("b"), **b} for b in (blocks or [])]
    return s


def _text_block(heading: str, body: str) -> dict[str, Any]:
    return {"type": "text", "settings": {"heading": heading, "body": body}}


MENU = [
    {"label": "Shop", "url": "/search"},
    {"label": "New in", "url": "/search?sort=newest"},
    {"label": "About", "url": "/pages/about"},
    {"label": "Contact", "url": "/pages/contact"},
]


def _footer(spec: dict[str, Any]) -> dict[str, Any]:
    return _s(
        "footer",
        {
            "columns": [
                {
                    "title": "Shop",
                    "links": [
                        {"label": "All products", "url": "/search"},
                        {"label": "New arrivals", "url": "/search?sort=newest"},
                    ],
                },
                {
                    "title": "Help",
                    "links": [
                        {"label": "Shipping & returns", "url": "/pages/faq"},
                        {"label": "Contact us", "url": "/pages/contact"},
                        {"label": "My orders", "url": "/account/orders"},
                    ],
                },
                {"title": "Company", "links": [{"label": "Our story", "url": "/pages/about"}]},
            ],
            "social": [],
            "copyright": f"© {spec['name']}. All rights reserved.",
        },
        {
            "background_color": spec["footer_bg"],
            "text_color": spec["footer_text"],
            "padding_top": "lg",
            "padding_bottom": "lg",
        },
    )


def _header(spec: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        _s(
            "announcement_bar",
            {"text": spec["announcement"], "label": "Shop now", "url": "/search"},
            {
                "background_color": spec["bar_bg"],
                "text_color": spec["bar_text"],
                "padding_top": "sm",
                "padding_bottom": "sm",
                "align": "center",
            },
        ),
        _s(
            "header",
            {"menu": spec.get("menu", MENU), "sticky": True, **spec.get("header", {})},
            {"background_color": spec["header_bg"], "text_color": spec["header_text"]},
        ),
    ]


def _home(spec: dict[str, Any]) -> list[dict[str, Any]]:
    code = spec["code"]
    art = lambda n: ART.format(code=code, name=n)  # noqa: E731
    if spec.get("slider"):
        top = _s(
            "image_slider",
            {
                "slides": [
                    {
                        "image": art("hero"),
                        "heading": h,
                        "text": t,
                        "button_label": "Shop now",
                        "button_url": "/search",
                    }
                    for h, t in spec["slides"]
                ],
                "autoplay": True,
                "interval": 6,
            },
            {"padding_top": "none", "padding_bottom": "none", "width": "full"},
        )
    else:
        top = _s(
            "hero_banner",
            {
                "heading": spec["hero_heading"],
                "subheading": spec["hero_text"],
                "image": art("hero"),
                "overlay": spec.get("overlay", 25),
                "text_style": spec.get("hero_style", "light"),
                "button_label": spec.get("hero_button", "Shop the collection"),
                "button_url": "/search",
                "height": "lg",
            },
            {
                "align": spec.get("hero_align", "center"),
                "padding_top": "none",
                "padding_bottom": "none",
                "width": "full",
                "heading_size": "xl",
            },
        )
    categories = _s(
        "category_grid",
        {
            "heading": spec["categories_heading"],
            "source": "manual",
            "items": [
                {"title": title, "image": art(f"cat-{i + 1}"), "url": f"/search?q={q}"}
                for i, (title, q) in enumerate(spec["categories"])
            ],
            "columns": "4",
        },
        {"align": "center", "padding_top": "lg"},
    )
    promo = _s(
        "promotional_banner",
        {
            "heading": spec["promo_heading"],
            "text": spec["promo_text"],
            "image": art("promo"),
            "button_label": spec.get("promo_button", "Explore"),
            "button_url": "/search",
            "layout": spec.get("promo_layout", "right"),
        },
        {
            "background_color": spec["soft_bg"],
            "padding_top": "lg",
            "padding_bottom": "lg",
            "radius": spec.get("section_radius", "none"),
        },
    )
    values = _s(
        "columns",
        {"heading": "", "count": "3"},
        {
            "background_color": spec["values_bg"],
            "text_color": spec.get("values_text", ""),
            "align": "center",
            "padding_top": "lg",
            "padding_bottom": "lg",
        },
        [_text_block(h, b) for h, b in spec["values"]],
    )
    reviews = _s(
        "testimonials",
        {
            "heading": "Loved by our customers",
            "items": [
                {"quote": q, "author": a, "role": r, "avatar": "", "rating": 5}
                for q, a, r in spec["reviews"]
            ],
        },
        {"align": "center", "padding_top": "lg", "padding_bottom": "lg"},
    )
    newsletter = _s(
        "newsletter",
        {
            "heading": spec["newsletter_heading"],
            "text": spec["newsletter_text"],
            "placeholder": "Your email address",
            "button_label": "Subscribe",
        },
        {
            "background_color": spec["soft_bg"],
            "align": "center",
            "padding_top": "xl",
            "padding_bottom": "xl",
            "width": "narrow",
        },
    )
    products = [
        _s(
            "featured_products",
            {"heading": spec["featured_heading"], "limit": 8, "columns": "4"},
            {"padding_top": "lg"},
        ),
        _s("new_arrivals", {"heading": "Just arrived", "limit": 4, "columns": "4"}),
    ]
    order = spec.get("order", "default")
    if order == "story_first":  # brand story before products (jewellery, bakery, home)
        body = [top, values, categories, *products[:1], promo, products[1], reviews, newsletter]
    else:
        body = [top, categories, *products[:1], promo, values, products[1], reviews, newsletter]
    return [*_header(spec), *body, _footer(spec)]


def _artisan_home(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Template 9 (Cozy Artisan): editorial split hero, category circles, maker story, bento
    tiles. Every image slot is left blank for the store's own photos (no artwork ships)."""
    soft = spec["soft_bg"]
    hero = _s(
        "hero_banner",
        {
            "eyebrow": spec["hero_eyebrow"],
            "heading": spec["hero_heading"],
            "subheading": spec["hero_text"],
            "image": "",
            "overlay": 0,
            "text_style": "dark",
            "button_label": spec["hero_button"],
            "button_url": "/search",
            "button2_label": "Our story",
            "button2_url": "/pages/about",
            "height": "lg",
            "layout": "split",
        },
        {
            "background_color": soft,
            "padding_top": "none",
            "padding_bottom": "none",
            "width": "full",
        },
    )
    categories = _s(
        "category_grid",
        {
            "heading": spec["categories_heading"],
            "source": "top_level",
            "items": [],
            "columns": "4",
            "style": "circles",
        },
        {"align": "center", "padding_top": "xl", "padding_bottom": "lg"},
    )
    featured = _s(
        "featured_products",
        {"heading": spec["featured_heading"], "limit": 8, "columns": "4"},
        {"padding_top": "lg", "padding_bottom": "lg"},
    )
    story = _s(
        "promotional_banner",
        {
            "heading": spec["promo_heading"],
            "text": spec["promo_text"],
            "image": "",
            "button_label": spec["promo_button"],
            "button_url": "/pages/about",
            "layout": "left",
        },
        {"background_color": soft, "padding_top": "xl", "padding_bottom": "xl"},
    )
    bento = _s(
        "bento_grid",
        {"eyebrow": "Explore by craft", "heading": spec["bento_heading"], "text": ""},
        {"align": "center", "padding_top": "xl", "padding_bottom": "lg"},
        [
            {
                "type": "tile",
                "settings": {
                    "image": "",
                    "heading": h,
                    "text": t,
                    "label": "Browse",
                    "url": f"/search?q={q}",
                    "size": size,
                    "background_color": "",
                    "text_color": "",
                },
            }
            for size, h, t, q in spec["bento"]
        ],
    )
    best = _s(
        "best_sellers",
        {"heading": "Most loved", "limit": 4, "columns": "4"},
        {"padding_top": "lg", "padding_bottom": "lg"},
    )
    values = _s(
        "columns",
        {"heading": spec["values_heading"], "count": "4"},
        {
            "background_color": spec["values_bg"],
            "text_color": spec["values_text"],
            "align": "center",
            "padding_top": "xl",
            "padding_bottom": "xl",
        },
        [_text_block(h, b) for h, b in spec["values"]],
    )
    reviews = _s(
        "testimonials",
        {
            "heading": "Notes from happy homes",
            "items": [
                {"quote": q, "author": a, "role": r, "avatar": "", "rating": 5}
                for q, a, r in spec["reviews"]
            ],
        },
        {"align": "center", "padding_top": "xl", "padding_bottom": "lg"},
    )
    newsletter = _s(
        "newsletter",
        {
            "heading": spec["newsletter_heading"],
            "text": spec["newsletter_text"],
            "placeholder": "Your email address",
            "button_label": "Join",
        },
        {
            "background_color": soft,
            "align": "center",
            "padding_top": "xl",
            "padding_bottom": "xl",
            "width": "narrow",
            "radius": "lg",
            "border_width": 1,
            "border_color": spec["border"],
        },
    )
    # Optional: hidden on every device until the owner adds photos and turns it on.
    gallery = _s(
        "columns",
        {"heading": "From our studio", "count": "4"},
        {"align": "center", "padding_top": "lg", "hide_on": ["desktop", "tablet", "mobile"]},
        [{"type": "image", "settings": {"image": "", "alt": "", "url": ""}} for _ in range(4)],
    )
    body = [hero, categories, featured, story, bento, best, values, reviews, newsletter, gallery]
    return [*_header(spec), *body, _footer(spec)]


def _about(spec: dict[str, Any]) -> list[dict[str, Any]]:
    if spec.get("layout") == "artisan":
        return _artisan_about(spec)
    return [
        *_header(spec),
        _s(
            "hero_banner",
            {
                "heading": f"About {spec['name']}",
                "subheading": spec["tagline"],
                "image": ART.format(code=spec["code"], name="promo"),
                "overlay": 35 if spec.get("hero_style") != "dark" else 30,
                "text_style": spec.get("hero_style", "light"),
                "button_label": "",
                "button_url": "",
                "height": "sm",
            },
            {"align": "center", "padding_top": "none", "padding_bottom": "none", "width": "full"},
        ),
        _s(
            "rich_text",
            {"heading": "Our story", "body": spec["story"]},
            {"width": "narrow", "padding_top": "xl"},
        ),
        _s(
            "columns",
            {"heading": "What we stand for", "count": "3"},
            {
                "background_color": spec["soft_bg"],
                "align": "center",
                "padding_top": "lg",
                "padding_bottom": "lg",
            },
            [_text_block(h, b) for h, b in spec["values"]],
        ),
        _s(
            "rich_text",
            {
                "heading": "Come and say hello",
                "body": "Questions about an order or a product? We are happy to help.",
                "button_label": "Contact us",
                "button_url": "/pages/contact",
            },
            {"align": "center", "width": "narrow", "padding_bottom": "xl"},
        ),
        _footer(spec),
    ]


def _artisan_about(spec: dict[str, Any]) -> list[dict[str, Any]]:
    soft = spec["soft_bg"]
    return [
        *_header(spec),
        _s(
            "hero_banner",
            {
                "eyebrow": "Our story",
                "heading": f"About {spec['name']}",
                "subheading": spec["tagline"],
                "image": "",
                "overlay": 0,
                "text_style": "dark",
                "button_label": "",
                "button_url": "",
                "height": "md",
                "layout": "split",
            },
            {
                "background_color": soft,
                "padding_top": "none",
                "padding_bottom": "none",
                "width": "full",
            },
        ),
        _s(
            "rich_text",
            {"heading": "How it started", "body": spec["story"]},
            {"width": "narrow", "padding_top": "xl"},
        ),
        _s(
            "promotional_banner",
            {
                "heading": "Inside the studio",
                "text": spec["studio_text"],
                "image": "",
                "button_label": "",
                "button_url": "",
                "layout": "right",
            },
            {"padding_top": "lg", "padding_bottom": "lg"},
        ),
        _s(
            "columns",
            {"heading": "What we stand for", "count": "4"},
            {
                "background_color": spec["values_bg"],
                "text_color": spec["values_text"],
                "align": "center",
                "padding_top": "xl",
                "padding_bottom": "xl",
            },
            [_text_block(h, b) for h, b in spec["values"]],
        ),
        _s(
            "rich_text",
            {
                "heading": "Have something special in mind?",
                "body": "We take a few custom orders every month. Tell us what you would like.",
                "button_label": "Contact us",
                "button_url": "/pages/contact",
            },
            {"align": "center", "width": "narrow", "padding_top": "xl", "padding_bottom": "xl"},
        ),
        _footer(spec),
    ]


def _contact(spec: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        *_header(spec),
        _s(
            "rich_text",
            {
                "heading": "Contact us",
                "body": "We usually reply within one working day. Replace these details "
                "with your own in the page editor.",
            },
            {"align": "center", "width": "narrow", "padding_top": "xl"},
        ),
        _s(
            "columns",
            {"heading": "", "count": "3"},
            {"align": "center", "padding_bottom": "xl"},
            [
                _text_block("Email", "hello@yourstore.in"),
                _text_block("Phone / WhatsApp", "+91 98765 43210\nMon-Sat, 10am-7pm"),
                _text_block("Visit us", "Your shop address\nCity, State PIN"),
            ],
        ),
        _footer(spec),
    ]


def _faq(spec: dict[str, Any]) -> list[dict[str, Any]]:
    qa = [
        (
            "How long does delivery take?",
            "Orders ship within 1-2 working days. Delivery usually takes 2-5 days in metro cities "
            "and 4-7 days elsewhere. You get a tracking link as soon as your order ships.",
        ),
        (
            "Do you offer cash on delivery?",
            "Yes, cash on delivery is available on most orders. You can also pay online by UPI, "
            "card or net banking at checkout.",
        ),
        (
            "What is your return policy?",
            "Not happy? Request a return from your account within the return window shown on your "
            "order. Once we receive the item, your refund is processed to the original payment "
            "method.",
        ),
        (
            "How do I track my order?",
            "Sign in and open My orders. Every shipment shows its courier and tracking number.",
        ),
    ]
    return [
        *_header(spec),
        _s(
            "rich_text",
            {
                "heading": "Shipping, returns & FAQ",
                "body": "Everything you need to know before you order.",
            },
            {"align": "center", "width": "narrow", "padding_top": "xl"},
        ),
        *[
            _s(
                "rich_text",
                {"heading": q, "body": a},
                {
                    "width": "narrow",
                    "padding_top": "sm",
                    "padding_bottom": "sm",
                    "heading_size": "sm",
                },
            )
            for q, a in qa
        ],
        _s(
            "rich_text",
            {
                "heading": "Still have a question?",
                "body": "",
                "button_label": "Contact us",
                "button_url": "/pages/contact",
            },
            {"align": "center", "width": "narrow", "padding_top": "lg", "padding_bottom": "xl"},
        ),
        _footer(spec),
    ]


def _content(spec: dict[str, Any]) -> dict[str, Any]:
    return {
        "theme": {**spec["theme"], "logo": "", "favicon": ""},
        "pages": [
            {
                "slug": "home",
                "title": "Home",
                "is_home": True,
                "sections": _artisan_home(spec) if spec.get("layout") == "artisan" else _home(spec),
            },
            {"slug": "about", "title": "About us", "is_home": False, "sections": _about(spec)},
            {"slug": "contact", "title": "Contact", "is_home": False, "sections": _contact(spec)},
            {"slug": "faq", "title": "Shipping & FAQ", "is_home": False, "sections": _faq(spec)},
        ],
    }


# ---------------------------------------------------------------------------
# The 9 templates
# ---------------------------------------------------------------------------
SPECS: list[dict[str, Any]] = [
    {
        "code": "fashion",
        "name": "Atelier",
        "label": "Fashion & Apparel",
        "description": "Bold, editorial look for clothing and accessories. Elegant serif headings, "
        "warm terracotta tones and big imagery.",
        "theme": {
            "primary": "#1f1d1b",
            "secondary": "#c46a4e",
            "background": "#fffaf7",
            "text": "#1f1d1b",
            "heading_font": "playfair",
            "body_font": "inter",
            "radius": "none",
            "button_style": "solid",
        },
        "announcement": "Free shipping on orders over ₹1,499 · Easy 15-day returns",
        "bar_bg": "#1f1d1b",
        "bar_text": "#fffaf7",
        "header_bg": "#fffaf7",
        "header_text": "#1f1d1b",
        "hero_heading": "The new season edit",
        "hero_text": "Effortless pieces, made to be lived in.",
        "hero_button": "Shop the edit",
        "overlay": 30,
        "hero_style": "dark",
        "hero_align": "left",
        "categories_heading": "Shop by category",
        "categories": [
            ("Women", "women"),
            ("Men", "men"),
            ("Accessories", "accessories"),
            ("Footwear", "footwear"),
        ],
        "featured_heading": "Trending now",
        "promo_heading": "Up to 30% off the summer collection",
        "promo_text": "Linen, cotton and breezy silhouettes. While stocks last.",
        "promo_button": "Shop the sale",
        "soft_bg": "#f6ece7",
        "values_bg": "#1f1d1b",
        "values_text": "#fffaf7",
        "values": [
            ("Thoughtfully made", "Natural fabrics and careful finishing."),
            ("Fits you love", "Detailed size guides on every product."),
            ("Easy returns", "15 days to change your mind."),
        ],
        "reviews": [
            ("The fabric quality is beautiful and the fit is perfect.", "Ananya", "Mumbai"),
            ("My go-to store for workwear now. Fast delivery too!", "Rohit", "Bengaluru"),
            ("Exchanged a size in two days. Very smooth.", "Meera", "Pune"),
        ],
        "newsletter_heading": "Join the list",
        "newsletter_text": "First look at new drops and members-only offers.",
        "footer_bg": "#1f1d1b",
        "footer_text": "#e9d5cc",
        "tagline": "Modern clothing, made with care.",
        "story": "We design wardrobe staples that last beyond a season, working with small "
        "workshops and natural fabrics. Every piece is made to be worn often and loved "
        "for years.",
    },
    {
        "code": "electronics",
        "name": "Voltage",
        "label": "Electronics & Gadgets",
        "description": "Dark, modern design for gadgets, phones and accessories. Sharp lines and "
        "electric-blue accents.",
        "slider": True,
        "slides": [
            ("Next-gen audio is here", "Noise cancelling, all-day battery, studio sound."),
            ("Smart home, simplified", "Lights, plugs and cameras that just work."),
            ("Accessories for every device", "Chargers, cases and cables that last."),
        ],
        "theme": {
            "primary": "#2563eb",
            "secondary": "#22d3ee",
            "background": "#ffffff",
            "text": "#0f172a",
            "heading_font": "montserrat",
            "body_font": "inter",
            "radius": "sm",
            "button_style": "solid",
        },
        "announcement": "Free express delivery over ₹999 · 1-year warranty on all products",
        "bar_bg": "#0b1220",
        "bar_text": "#7dd3fc",
        "header_bg": "#0b1220",
        "header_text": "#e2e8f0",
        "categories_heading": "Browse categories",
        "categories": [
            ("Audio", "audio"),
            ("Smart home", "smart"),
            ("Mobile accessories", "mobile"),
            ("Computing", "laptop"),
        ],
        "featured_heading": "Top picks",
        "section_radius": "md",
        "promo_heading": "Upgrade day: extra 10% off with UPI",
        "promo_text": "On headphones, smartwatches and speakers. Limited time.",
        "promo_button": "Grab the deal",
        "promo_layout": "left",
        "soft_bg": "#eff6ff",
        "values_bg": "#0b1220",
        "values_text": "#e2e8f0",
        "values": [
            ("Genuine products", "100% original, with GST invoice."),
            ("Fast shipping", "Dispatched within 24 hours."),
            ("Warranty support", "Hassle-free replacements."),
        ],
        "reviews": [
            ("Ordered at night, arrived next afternoon. Sealed and genuine.", "Karthik", "Chennai"),
            ("Great prices and they actually answer support chats.", "Sneha", "Hyderabad"),
            ("The earbuds sound amazing for the price.", "Arjun", "Delhi"),
        ],
        "newsletter_heading": "Get the best deals first",
        "newsletter_text": "Launches, price drops and exclusive coupons.",
        "footer_bg": "#0b1220",
        "footer_text": "#94a3b8",
        "tagline": "Tech that makes life easier.",
        "story": "We test every gadget we sell. If we would not use it ourselves, it does not "
        "make the shelf. Honest specs, fair prices and real support after you buy.",
    },
    {
        "code": "grocery",
        "name": "Fresh Basket",
        "label": "Grocery & Organic",
        "description": "Fresh, friendly design for grocery, organic and daily-needs stores. Leafy "
        "greens, rounded corners and cheerful colours.",
        "theme": {
            "primary": "#2f7d32",
            "secondary": "#f97316",
            "background": "#fffdf7",
            "text": "#1c2b1d",
            "heading_font": "poppins",
            "body_font": "poppins",
            "radius": "lg",
            "button_style": "pill",
        },
        "announcement": "Same-day delivery before 2 PM · Free delivery on orders above ₹499",
        "bar_bg": "#2f7d32",
        "bar_text": "#ffffff",
        "header_bg": "#fffdf7",
        "header_text": "#1c2b1d",
        "hero_heading": "Farm-fresh, delivered today",
        "hero_text": "Fruits, vegetables and pantry staples from trusted local farms.",
        "hero_button": "Start shopping",
        "overlay": 25,
        "hero_style": "dark",
        "hero_align": "left",
        "categories_heading": "Shop fresh",
        "categories": [
            ("Fruits", "fruits"),
            ("Vegetables", "vegetables"),
            ("Dairy & eggs", "dairy"),
            ("Pantry", "pantry"),
        ],
        "featured_heading": "Bestsellers this week",
        "section_radius": "lg",
        "promo_heading": "Organic week: 20% off",
        "promo_text": "Certified organic produce at everyday prices.",
        "promo_button": "Shop organic",
        "soft_bg": "#eef6e4",
        "values_bg": "#fff7e6",
        "values": [
            ("Picked this morning", "Straight from farms to your door."),
            ("Quality checked", "Every item hand-picked and packed."),
            ("Pay on delivery", "Cash, UPI or card at your doorstep."),
        ],
        "reviews": [
            ("Vegetables are always fresh, and the delivery is on time.", "Lakshmi", "Coimbatore"),
            ("Love the organic range. Prices are fair.", "Vikram", "Jaipur"),
            ("Saves me a trip to the market every week.", "Priya", "Ahmedabad"),
        ],
        "newsletter_heading": "Weekly offers in your inbox",
        "newsletter_text": "Seasonal produce, recipes and member deals.",
        "footer_bg": "#1c2b1d",
        "footer_text": "#cfe5c4",
        "tagline": "Good food, closer to the farm.",
        "story": "We work directly with farmers near you, so produce reaches your kitchen within "
        "hours of harvest. Fair prices for growers, fresher food for you.",
    },
    {
        "code": "home-decor",
        "name": "Hearth",
        "label": "Home & Decor",
        "description": "Warm, airy design for furniture, decor and lifestyle brands. "
        "Soft neutrals, "
        "sage greens and calm typography.",
        "theme": {
            "primary": "#6b4f3a",
            "secondary": "#8a9a7b",
            "background": "#faf7f2",
            "text": "#2b2420",
            "heading_font": "lora",
            "body_font": "inter",
            "radius": "md",
            "button_style": "outline",
        },
        "announcement": "Free delivery & installation in select cities",
        "bar_bg": "#efe7dc",
        "bar_text": "#6b4f3a",
        "header_bg": "#faf7f2",
        "header_text": "#2b2420",
        "hero_heading": "Make yourself at home",
        "hero_text": "Handcrafted decor and furniture for calm, beautiful spaces.",
        "hero_button": "Explore the collection",
        "overlay": 30,
        "hero_style": "dark",
        "order": "story_first",
        "categories_heading": "Shop by room",
        "categories": [
            ("Living room", "living"),
            ("Bedroom", "bedroom"),
            ("Lighting", "lamp"),
            ("Kitchen & dining", "kitchen"),
        ],
        "featured_heading": "Our favourites",
        "section_radius": "md",
        "promo_heading": "The festive home edit",
        "promo_text": "Lamps, throws and tableware to welcome guests in style.",
        "promo_button": "Shop the edit",
        "soft_bg": "#efe7dc",
        "values_bg": "#faf7f2",
        "values": [
            ("Crafted by artisans", "Supporting makers across India."),
            ("Built to last", "Solid materials and honest finishes."),
            ("Careful delivery", "Packed and delivered with care."),
        ],
        "reviews": [
            ("The lamp looks even better in person. Beautifully packed.", "Nisha", "Kochi"),
            ("Our living room feels completely new.", "Aditya", "Gurugram"),
            ("Lovely quality and the team helped me choose sizes.", "Farah", "Lucknow"),
        ],
        "newsletter_heading": "Ideas for your home",
        "newsletter_text": "Styling tips, new collections and private sales.",
        "footer_bg": "#2b2420",
        "footer_text": "#d9cbb6",
        "tagline": "Calm, handcrafted spaces.",
        "story": "Our pieces are made by artisans who have practised their craft for generations. "
        "We pair their skill with clean, modern design for homes that feel warm and "
        "personal.",
    },
    {
        "code": "beauty",
        "name": "Bloom",
        "label": "Beauty & Cosmetics",
        "description": "Soft, elegant design for skincare, makeup and wellness. Pastel tones, "
        "pill buttons and graceful headings.",
        "theme": {
            "primary": "#c2577a",
            "secondary": "#9d7cd8",
            "background": "#fffafb",
            "text": "#3b2a33",
            "heading_font": "playfair",
            "body_font": "poppins",
            "radius": "lg",
            "button_style": "pill",
        },
        "announcement": "Free gift on orders over ₹1,299 · Cruelty-free & dermatologically tested",
        "bar_bg": "#f9d6dc",
        "bar_text": "#7a2e4b",
        "header_bg": "#fffafb",
        "header_text": "#3b2a33",
        "hero_heading": "Glow, naturally",
        "hero_text": "Clean skincare and makeup made with gentle, effective ingredients.",
        "hero_button": "Discover the range",
        "overlay": 25,
        "hero_style": "dark",
        "categories_heading": "Shop by concern",
        "categories": [
            ("Skincare", "skin"),
            ("Makeup", "makeup"),
            ("Hair care", "hair"),
            ("Bath & body", "body"),
        ],
        "featured_heading": "Customer favourites",
        "section_radius": "lg",
        "promo_heading": "Build your routine, save 15%",
        "promo_text": "Pick any three products from our skincare range.",
        "promo_button": "Build a routine",
        "soft_bg": "#fbe9ee",
        "values_bg": "#f3ecfb",
        "values": [
            ("Clean formulas", "No parabens, no sulphates."),
            ("Cruelty-free", "Never tested on animals."),
            ("Made for Indian skin", "Tested in our climate."),
        ],
        "reviews": [
            ("My skin has never felt this calm. Repurchasing for sure!", "Isha", "Kolkata"),
            ("Gorgeous packaging and the serum actually works.", "Tanvi", "Indore"),
            ("Gentle enough for my sensitive skin.", "Zoya", "Bhopal"),
        ],
        "newsletter_heading": "Join the Bloom club",
        "newsletter_text": "Skincare tips, launches and members-only gifts.",
        "footer_bg": "#3b2a33",
        "footer_text": "#f3d3dd",
        "tagline": "Gentle beauty, real results.",
        "story": "We started Bloom to make skincare simple and honest: fewer, better ingredients "
        "that work for Indian skin and climate, with no harsh chemicals.",
    },
    {
        "code": "jewellery",
        "name": "Aurum",
        "label": "Jewellery",
        "description": "Luxurious black-and-gold design for jewellery, watches and premium "
        "accessories. Refined serif typography.",
        "theme": {
            "primary": "#b8892f",
            "secondary": "#e9d8a6",
            "background": "#0f0e0c",
            "text": "#f5efe0",
            "heading_font": "playfair",
            "body_font": "lora",
            "radius": "none",
            "button_style": "outline",
        },
        "announcement": "BIS hallmarked gold · Free insured shipping across India",
        "bar_bg": "#b8892f",
        "bar_text": "#0f0e0c",
        "header_bg": "#0f0e0c",
        "header_text": "#f5efe0",
        "hero_heading": "Timeless, by design",
        "hero_text": "Handcrafted gold and diamond jewellery for every occasion.",
        "hero_button": "View collections",
        "overlay": 20,
        "order": "story_first",
        "categories_heading": "Collections",
        "categories": [
            ("Rings", "ring"),
            ("Necklaces", "necklace"),
            ("Earrings", "earring"),
            ("Bangles", "bangle"),
        ],
        "featured_heading": "Signature pieces",
        "promo_heading": "The bridal collection",
        "promo_text": "Heirloom-quality pieces for your most special day.",
        "promo_button": "Book a consultation",
        "soft_bg": "#1a1814",
        "values_bg": "#0f0e0c",
        "values_text": "#e9d8a6",
        "values": [
            ("Certified purity", "BIS hallmarked and certified."),
            ("Lifetime exchange", "Exchange at current gold value."),
            ("Insured delivery", "Fully insured, discreet packaging."),
        ],
        "reviews": [
            ("Stunning craftsmanship. My mother loved her necklace.", "Kavya", "Hyderabad"),
            ("The ring arrived beautifully packed with certificates.", "Rahul", "Surat"),
            ("Elegant designs that feel truly special.", "Divya", "Chandigarh"),
        ],
        "newsletter_heading": "Private previews",
        "newsletter_text": "Be first to see new collections and events.",
        "footer_bg": "#0f0e0c",
        "footer_text": "#c9b27a",
        "tagline": "Heirlooms for the next generation.",
        "story": "For three generations our family has crafted jewellery meant to be passed down. "
        "Every piece is hallmarked, hand-finished and made to be treasured.",
    },
    {
        "code": "bakery",
        "name": "Crumb & Co",
        "label": "Bakery & Food",
        "description": "Warm, playful design for bakeries, cafes, sweets and home food brands. "
        "Caramel tones and friendly rounded shapes.",
        "theme": {
            "primary": "#a0522d",
            "secondary": "#f2c27a",
            "background": "#fffaf3",
            "text": "#3b2418",
            "heading_font": "lora",
            "body_font": "poppins",
            "radius": "lg",
            "button_style": "pill",
        },
        "announcement": "Baked fresh every morning · Order by 6 PM for next-day delivery",
        "bar_bg": "#3b2418",
        "bar_text": "#f2c27a",
        "header_bg": "#fffaf3",
        "header_text": "#3b2418",
        "hero_heading": "Baked fresh, every morning",
        "hero_text": "Breads, cakes and treats made by hand with real butter and love.",
        "hero_button": "Order now",
        "overlay": 25,
        "hero_style": "dark",
        "hero_align": "left",
        "order": "story_first",
        "categories_heading": "What are you craving?",
        "categories": [
            ("Breads", "bread"),
            ("Cakes", "cake"),
            ("Cookies", "cookie"),
            ("Gift boxes", "gift"),
        ],
        "featured_heading": "Today's specials",
        "section_radius": "lg",
        "promo_heading": "Celebration cakes, made to order",
        "promo_text": "Birthdays, anniversaries and everything in between. Order 48 hours ahead.",
        "promo_button": "Order a cake",
        "soft_bg": "#fdebd3",
        "values_bg": "#fffaf3",
        "values": [
            ("Small batches", "Baked fresh in small batches daily."),
            ("Real ingredients", "Real butter, no preservatives."),
            ("Eggless options", "Plenty of eggless treats."),
        ],
        "reviews": [
            ("The sourdough is the best I've had outside of Europe!", "Sameer", "Mumbai"),
            ("Ordered a birthday cake: delicious and beautiful.", "Pooja", "Nagpur"),
            ("Our weekend tradition now. The cookies vanish in minutes.", "Neha", "Goa"),
        ],
        "newsletter_heading": "Fresh from the oven",
        "newsletter_text": "New bakes, seasonal treats and weekend offers.",
        "footer_bg": "#3b2418",
        "footer_text": "#f6dcb8",
        "tagline": "Real food, baked with love.",
        "story": "What began in a home kitchen is now a neighbourhood favourite. We still bake "
        "everything by hand, every morning, with simple ingredients you can pronounce.",
    },
    {
        "code": "minimal",
        "name": "Essentials",
        "label": "Minimal (any business)",
        "description": "Clean, minimal design that suits any store. Lots of white space, crisp "
        "typography and a single blue accent.",
        "theme": {
            "primary": "#111111",
            "secondary": "#2563eb",
            "background": "#ffffff",
            "text": "#111111",
            "heading_font": "inter",
            "body_font": "inter",
            "radius": "sm",
            "button_style": "solid",
        },
        "announcement": "Free shipping on all orders above ₹999",
        "bar_bg": "#f5f5f4",
        "bar_text": "#111111",
        "header_bg": "#ffffff",
        "header_text": "#111111",
        "hero_heading": "Simple. Useful. Yours.",
        "hero_text": "Thoughtfully chosen products for everyday life.",
        "hero_button": "Shop all",
        "overlay": 20,
        "hero_style": "dark",
        "hero_align": "left",
        "categories_heading": "Categories",
        "categories": [
            ("New in", "new"),
            ("Bestsellers", "best"),
            ("Essentials", "essential"),
            ("Gifts", "gift"),
        ],
        "featured_heading": "Featured",
        "promo_heading": "Less, but better",
        "promo_text": "A focused range of products we truly believe in.",
        "promo_button": "Learn more",
        "soft_bg": "#f5f5f4",
        "values_bg": "#ffffff",
        "values": [
            ("Quality first", "Only products we would use ourselves."),
            ("Fair prices", "No inflated MRPs, no gimmicks."),
            ("Here to help", "Real people answer every message."),
        ],
        "reviews": [
            ("Exactly as described, delivered quickly.", "Aman", "Noida"),
            ("Clean website, easy checkout, great product.", "Ritu", "Dehradun"),
            ("Will definitely order again.", "Sanjay", "Vadodara"),
        ],
        "newsletter_heading": "Stay in the loop",
        "newsletter_text": "Occasional emails. New products and offers only.",
        "footer_bg": "#111111",
        "footer_text": "#d6d3d1",
        "tagline": "Less, but better.",
        "story": "We keep our range small on purpose: every product is chosen because it is "
        "useful, well made and fairly priced.",
    },
    {
        # Template 9. No artwork ships with it: every image slot stays blank for the store's
        # own photos (see docs/TEMPLATE_9_ANALYSIS.md).
        "code": "cozy-artisan",
        "name": "Cozy Artisan",
        "label": "Handmade & Artisan",
        "layout": "artisan",
        "description": "Warm, editorial boutique for handmade goods: crochet and knitting, "
        "ceramics, handmade jewellery and gifts. Cream and clay tones, Playfair headings, "
        "category circles and a bento grid.",
        "theme": {
            "primary": "#6b2d16",
            "secondary": "#e07a86",
            "background": "#fbf7f2",
            "text": "#2b1a12",
            "heading_font": "playfair",
            "body_font": "nunito_sans",
            "radius": "md",
            "button_style": "solid",
            "look": "artisan",
        },
        "menu": [
            {"label": "Shop", "url": "/search"},
            {"label": "New in", "url": "/search?sort=newest"},
            {"label": "Our story", "url": "/pages/about"},
            {"label": "FAQ", "url": "/pages/faq"},
            {"label": "Contact", "url": "/pages/contact"},
        ],
        "header": {
            "show_search": True,
            "show_wishlist": True,
            "link_style": "icons",
            "mobile_menu": "drawer",
        },
        "announcement": "Every piece is made by hand · Free shipping on orders over ₹999",
        "bar_bg": "#6b2d16",
        "bar_text": "#fbf7f2",
        "header_bg": "#ffffff",
        "header_text": "#6b2d16",
        "hero_eyebrow": "Made by hand",
        "hero_heading": "Slow-made pieces for a warmer home",
        "hero_text": "Small batches, natural materials and a lot of patience. Every piece is "
        "one of a kind.",
        "hero_button": "Shop the collection",
        "categories_heading": "Shop by craft",
        "categories": [],
        "featured_heading": "Fresh from the studio",
        "promo_heading": "Meet the hands behind every piece",
        "promo_text": "We are a small studio of makers. Each piece is planned, made and "
        "finished by one person, so no two are exactly alike.",
        "promo_button": "Read our story",
        "bento_heading": "What would you like to bring home?",
        "bento": [
            ("large", "Gifts made by hand", "Thoughtful pieces, wrapped and ready.", "gift"),
            ("wide", "Home & living", "Throws, coasters, baskets and more.", "home"),
            ("small", "Little ones", "Soft toys and baby wear.", "baby"),
            ("small", "Custom orders", "Your colours, your idea.", "custom"),
        ],
        "soft_bg": "#f4ece2",
        "border": "#e8d9c8",
        "values_heading": "Our craft promise",
        "values_bg": "#6b2d16",
        "values_text": "#fbf7f2",
        "values": [
            ("Handmade with care", "Made start to finish by one maker, never on a line."),
            ("Natural materials", "Cotton, wool, wood and clay, chosen to last."),
            ("One of a kind", "Small differences that make each piece yours."),
            ("Supporting makers", "Fair pay for every artisan we work with."),
        ],
        "reviews": [
            ("Even more beautiful in person, and wrapped like a gift.", "Meera", "Pune"),
            ("You can feel the care in every stitch. Ordering again.", "Arjun", "Bengaluru"),
            ("The custom piece was exactly what I asked for.", "Fatima", "Hyderabad"),
        ],
        "newsletter_heading": "Join the studio letter",
        "newsletter_text": "New pieces, small-batch drops and care tips. A few emails a month.",
        "footer_bg": "#f4ece2",
        "footer_text": "#4a2a1a",
        "tagline": "Slow-made pieces, made by hand with care.",
        "story": "It started at a kitchen table with one ball of yarn and an idea. Today we are a "
        "small studio of makers, but every piece is still made the slow way: by hand, in small "
        "batches, with materials we trust. Replace this with your own story in the page editor.",
        "studio_text": "Show your workspace, your tools and the people behind your brand. Upload "
        "a photo of your studio here.",
    },
]


def library_templates() -> list[dict[str, Any]]:
    """[{code, name, description, preview_image, content}] for every built-in template."""
    return [
        {
            "code": spec["code"],
            "name": f"{spec['name']} · {spec['label']}",
            "description": spec["description"],
            "preview_image": f"/templates/{spec['code']}/preview.jpg",
            "content": _content(spec),
        }
        for spec in SPECS
    ]
