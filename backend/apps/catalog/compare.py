"""Product comparison (Phase 14 step 9, module ``comparison``).

``GET /api/v1/store/compare?ids=`` returns up to 4 of the store's visible products, in the order
asked, with what a shopper compares: picture, price, rating, stock, and every specification any
of them has. Attributes come in the store's attribute order (``Attribute.position``, then name),
so mixed categories line up the same way for everyone; a product without a value shows none.
Hidden, draft and other stores' products are left out without saying why.
"""

from __future__ import annotations

import uuid
from typing import Any

from django.db.models import Avg, Count, Prefetch, Q

from apps.catalog import services
from apps.catalog.attributes import display_value
from apps.catalog.models import Attribute, ProductMedia, ProductVariant

MAX_PRODUCTS = 4
_HIDDEN_TYPES = (Attribute.Type.IMAGE, Attribute.Type.FILE)


class CompareError(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def parse_ids(raw: str) -> list[uuid.UUID]:
    """Comma-separated ids, first occurrence kept; not-ids are ignored. More than 4 is refused."""
    out: list[uuid.UUID] = []
    for part in (raw or "").split(",")[:50]:
        try:
            value = uuid.UUID(part.strip())
        except ValueError:
            continue
        if value not in out:
            out.append(value)
    if len(out) > MAX_PRODUCTS:
        raise CompareError(f"Compare at most {MAX_PRODUCTS} products.")
    return out


def compare(ids: list[uuid.UUID]) -> dict[str, Any]:
    from apps.catalog.api import _url, product_availability, visible_categories, visible_products
    from apps.orders.models import Review

    if not ids:
        return {"products": [], "attributes": []}
    media = Prefetch(
        "media",
        queryset=ProductMedia.objects.filter(variant__isnull=True).select_related("asset"),
    )
    found = {
        p.pk: p
        for p in visible_products(visible_categories())
        .filter(pk__in=ids)
        .prefetch_related(
            media,
            Prefetch("variants", queryset=ProductVariant.objects.filter(is_active=True)),
            "category_links",
        )
        .annotate(
            rating_avg=Avg("reviews__rating", filter=Q(reviews__status=Review.Status.PUBLISHED)),
            rating_count=Count(
                "reviews", filter=Q(reviews__status=Review.Status.PUBLISHED), distinct=True
            ),
        )
    }
    products = [found[i] for i in ids if i in found]
    if not products:
        return {"products": [], "attributes": []}

    category_ids = {link.category_id for p in products for link in p.category_links.all()}
    attrs = [
        a
        for a in services.applicable_attributes(list(category_ids))
        if a.is_specification and a.type not in _HIDDEN_TYPES
    ]
    specs = {a.code: (a, services.spec_of(a, a._opts)) for a in attrs}  # type: ignore[attr-defined]
    shown = sorted(
        (a for a in attrs if any(a.code in (p.attributes or {}) for p in products)),
        key=lambda a: (a.position, a.name.lower(), a.code),
    )
    stock = product_availability(products)

    rows = []
    for p in products:
        variants = list(p.variants.all())
        default = next((v for v in variants if v.is_default), variants[0] if variants else None)
        first_image = next(iter(p.media.all()), None)
        values = {}
        for a in shown:
            if a.code in (p.attributes or {}):
                try:
                    values[a.code] = display_value(specs[a.code][1], p.attributes[a.code])
                except (KeyError, TypeError, ValueError):
                    values[a.code] = str(p.attributes[a.code])
        rows.append(
            {
                "id": p.pk,
                "name": p.name,
                "slug": p.slug,
                "brand": p.brand,
                "image_url": _url(first_image.asset.file) if first_image else None,
                "price_min": p.price_min,
                "price_max": p.price_max,
                "compare_at_price": default.compare_at_price if default else None,
                "availability": stock[p.pk]["status"],
                "rating": round(float(p.rating_avg), 1) if p.rating_avg is not None else None,
                "review_count": p.rating_count,
                # Added straight from the table only when there is nothing to choose.
                "variant_id": (
                    default.pk if len(variants) == 1 and default and not p.is_customizable else None
                ),
                "values": values,
            }
        )
    return {"products": rows, "attributes": [{"code": a.code, "name": a.name} for a in shown]}
