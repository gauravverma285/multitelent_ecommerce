# Template 9 (Cozy Artisan): reference analysis and architecture findings

Date: 2026-12-16. Reference: the CozyLoops demo (`https://cozy-loops-red.vercel.app/`), the live
site behind the ThemeForest preview.

## 1. How the reference was inspected

The demo is a client-rendered React app: a plain HTTP fetch returns only an empty shell. It was
therefore rendered in headless Chromium, using the project's own Playwright. These were taken:

- full-page screenshots of 17 routes at 1440 px, and of the home page at 390 px;
- computed styles (fonts, colours, radii, section structure).

The screenshots stay in a local scratch folder, for analysis only. Nothing from the reference
(code, images, logo, text) is copied into the project.

Routes rendered: `/`, `/home-2`, `/home-3`, `/shop`, `/shop-sidebar`, `/shop-drawer`,
`/product/1`, `/cart`, `/wishlist`, `/checkout`, `/blog`, `/blog/1`, `/about`, `/contact`, `/faq`,
`/signin`, `/track-order`.

## 2. Observed design language

| Aspect | Observed |
|---|---|
| Fonts | Body and most headings in **Nunito Sans**. The page also loads Playfair Display, Outfit and Plus Jakarta Sans. Large display headings are heavy (700, about 60 px on the hero), with a two-tone heading: first line brown, second line rose. |
| Colours | Deep brown `#6C2C12` (text accents, primary buttons, headings); rose `#F88897` (secondary buttons, highlights, badges); creams `#FAF6F0`, `#FFF9F5`, `#F2ECE4`; sand borders `#EADFD4` and `#EADDD5`; tan `#A67C52`; amber `#F59E0B` for star ratings. |
| Shape | Buttons with small radius (4 px), uppercase, 14 px semibold. Product cards with 8–12 px radius, a thin sand border, a white body under a full-bleed square image, a small rose pill badge on the image, the category as a tiny uppercase eyebrow, a rating on the right, and the price with a small brown "Cart" pill. |
| Header | White. Logo on the left; centred uppercase menu (Home, About, Shop, Blog, Contact, Pages) with dropdowns; search, wishlist, bag and account icons on the right. One variant has a slim cream announcement line under the header. |
| Hero | Full-width soft cream photo slider, with text on the left: an uppercase eyebrow, a two-line heading, a short line, then "Shop now" (brown) and "Explore categories" (rose). |
| Feature strip | Four icon + title + one-line items right under the hero (handmade, quality yarn, gifting, sustainable). |
| Categories | Home 1: "category circles". Home 2: a **bento grid** of category tiles (one tall tile, one wide tile, two small tiles), with dark gradient captions on the photos. |
| Section titles | A small uppercase, letter-spaced eyebrow ("— SHOP BY CATEGORY —"), then a heavy title, centred or left with a "View all" link. |
| Editorial blocks | A full-width photo band with an overlaid message; an "artisan story" split block; a dark brown "weekly drop" band with a countdown and a coupon card; testimonial cards; blog cards; a dashed-border newsletter card. |
| Footer | Light cream. Logo and blurb, then four link columns (Quick links, Help & policies, Categories, Get in touch with icons). Bottom row: copyright and policy links. |
| Product page | Breadcrumb band; a large rounded gallery with thumbnails and zoom; a rose category eyebrow and a heavy brown title; rating; price with the compare-at price struck through; a stock pill; a material note; a quantity stepper; "Add to cart" (brown) and "Buy now" (rose); a shipping note card; tabs (care, shipping, reviews); share; "You may also love". |
| Motion | Framer Motion reveal-on-scroll. Sections are invisible until scrolled into view, which is why parts of the full-page screenshots are blank. |

Functional notes from the seller's listing: the demo's auth, cart, checkout, "UPI QR" and
admin run on browser localStorage with mock data. None of that is reused. This project keeps
its real cart, checkout, Razorpay and account APIs.

## 3. Images

The reference's photographs belong to the template's author. They are licensed only to buyers of
the ThemeForest item, under its own licence, so downloading them for this project would not be
permitted. **No image was downloaded.** Following the brief, every image slot in Template 9 is
left **blank**: an empty, neutral frame with the right proportions, ready for the store's own
uploads through the media library. Product and category images come from the store's own
catalogue.

## 4. Existing architecture (what Template 9 must fit into)

- **A template is data, not page code.** `backend/apps/builder/library.py` defines each built-in
  template as a theme plus four builder pages (Home, About, Contact, FAQ) made of the registered
  section types. `manage.py sync_store_templates` publishes them to the platform's template list.
  Applying a template copies it into the store's builder drafts; publishing makes it live. There
  are no per-template React pages.
- **Sections.**
  - The registry with typed fields lives in `apps/builder/sections.py`; theme fields are in
    `apps/builder/content.py`.
  - Validation fills missing fields with their defaults, so a new optional field leaves saved
    pages unchanged.
  - One shared renderer package, `web/packages/sections`, draws every section, both in the
    storefront and in the admin builder canvas.
  - The responsive rules use container queries, so the builder's tablet and phone previews
    match real devices.
  - The Flutter customer app renders a subset of section types natively and skips unknown types.
- **Theme.** Primary and accent colours, background, text, heading and body fonts from an
  allowlist, radius, and button style. The admin theme editor is generated from the schema, so new
  theme fields appear there automatically.
- **Shared app pages.**
  - Search and category listings (filters, sort), the product page, cart, checkout, wishlist,
    account, orders, and policies are shared by every template.
  - They use a generic shell that takes only the logo and the primary and accent colours from the
    published theme (the bootstrap `branding`).
- **Not in the platform today:** a blog (no model or API), a product quick view, alternative shop
  layouts, wishlist and search icons in the builder header, and header dropdown menus.
- **Missing images on the live site:** the section image helper renders nothing, so a promotion or
  hero without an image collapses. The 8 existing templates never hit this, because they ship
  artwork.

## 5. Consequences for the build

1. Template 9 is a new library spec (`cozy-artisan`), with its own home-page layout, built from
   sections stores already know how to edit, reorder, hide and restyle.
2. The features it needs are added as generic, opt-in builder options whose defaults keep today's
   rendering. The 8 existing templates do not change. Store pages already saved validate exactly
   as before.
3. Features that need new backend products (blog) or a redesign of the shared app pages (quick
   view, three shop layouts, order-tracking timeline) are not faked. They are listed as open items
   in the plan and the test report.
