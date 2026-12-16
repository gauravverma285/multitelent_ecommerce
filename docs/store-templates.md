# Built-in store templates

Nine ready-made designs a store can start from, then edit freely in the page builder.

| Code | Name | For | Style |
| --- | --- | --- | --- |
| `fashion` | Atelier | Fashion & Apparel | Blush and terracotta, Playfair headings, square corners |
| `electronics` | Voltage | Electronics & Gadgets | Dark navy, electric blue, image slider, Montserrat |
| `grocery` | Fresh Basket | Grocery & Organic | Greens and orange, Poppins, rounded, pill buttons |
| `home-decor` | Hearth | Home & Decor | Warm neutrals and sage, Lora headings, outline buttons |
| `beauty` | Bloom | Beauty & Cosmetics | Pastel pink and lavender, Playfair, pill buttons |
| `jewellery` | Aurum | Jewellery | Black and gold, Playfair and Lora, outline buttons |
| `bakery` | Crumb & Co | Bakery & Food | Cream and caramel, Lora, rounded, pill buttons |
| `minimal` | Essentials | Any business | White, black and one blue accent, Inter |
| `cozy-artisan` | Cozy Artisan | Handmade, Artisan & Boutique | Cream, brown and rose, Playfair and Nunito Sans, "artisan" look. Ships **no artwork**: image slots show as blank frames until the owner uploads photos |

Each template has a theme and four pages:
- **Home:** announcement bar, header, hero or slider, category tiles, featured products, a promotion, brand values, new arrivals, testimonials, newsletter and footer.
- **About.**
- **Contact.**
- **Shipping & FAQ.**

Cozy Artisan's home page is different: a split hero, category circles, a maker story, a bento grid, best sellers, a values band, testimonials, newsletter and an (off by default) photo gallery. It also turns on opt-in options that the other templates leave off: the theme's **Look** (artisan), header icons with search, wishlist and cart count, a drawer menu on phones, and the **Bento grid** section. See `docs/TEMPLATE_9_COMPONENTS.md`.

Product sections fill from the store's own catalog. On the live site they stay hidden until the store has products.

## How stores use them

Admin → Online store → **Browse templates**. The new-store dashboard also links there as its first "Getting started" step. In the gallery, an owner can:
- open a **live preview** that renders the template's real pages with its theme, with page tabs and desktop, tablet and mobile widths;
- click **Use this template**.

Applying a template copies it into the store's **drafts**:
- The previous drafts are kept as backup versions.
- The live site changes only when the owner publishes.
- Later changes to a template never touch stores that already applied it.

## Where things live

| What | Where |
| --- | --- |
| Template definitions (theme, sections, copy) | `backend/apps/builder/library.py` |
| Publish to the platform template list | `manage.py sync_store_templates` (adds missing; `--update` refreshes from code). Runs in `seed_dev` and in the production `migrate` job. |
| Artwork (original vector art, shipped as JPEG) | `web/apps/storefront/public/templates/<code>/` |
| Artwork generator | `web/apps/storefront/scripts/generate-template-art.py`, then `web/e2e/scripts/rasterize-template-art.mjs` (the Flutter apps cannot show SVG) |
| Gallery preview screenshots | `web/e2e/scripts/shoot-template-previews.mjs` (needs the local stack) |
| Gallery and preview UI | `web/apps/admin/src/features/builder/templates-screen.tsx` |

Template artwork is served by the storefront at `/templates/...` on every store host. In production, nginx routes it there for the admin too; in local development the admin proxies it to the storefront through `DEV_STOREFRONT_ORIGIN`.

## Adding a template

1. Add a spec to `SPECS` in `library.py`. Most fields are copy and colours; `_content()` builds the pages.
2. Add a painter for its code in the artwork generator. Run the generator and then the rasterizer. (Or ship no artwork and leave image values empty, as Cozy Artisan does.)
3. Run `manage.py sync_store_templates` locally, then the screenshot script for `preview.jpg` (`node scripts/shoot-template-previews.mjs <code>`).
4. `tests/test_store_templates.py` checks every template is valid and complete.
