# Template 9 (Cozy Artisan): implementation plan

Read [TEMPLATE_9_ANALYSIS.md](TEMPLATE_9_ANALYSIS.md) first. Rules:
- the 8 existing templates and every saved store page render exactly as before;
- every new option is opt-in;
- no blog, payment or other fake behaviour;
- no downloaded or random images;
- nothing is deployed.

## Template metadata

| Field | Value |
|---|---|
| Code (the project's template id) | `cozy-artisan` (the 9th built-in) |
| Name in the gallery | Cozy Artisan · Handmade & Artisan |
| For | Handmade goods, crochet and knitting, handcrafted gifts and jewellery, ceramics, craft and DIY supplies, independent makers |

**Theme:**
- colours: deep clay brown `#6B2D16`, dusty rose `#E07A86`, cream `#FBF7F2` background, warm
  near-black `#2B1A12` text;
- fonts: Playfair Display headings and Nunito Sans body;
- medium radius, solid buttons, and the new **artisan look**.

## Step 1: generic builder options (all opt-in)

| Where | Addition | Default keeps today's behaviour |
|---|---|---|
| Theme | Font `nunito_sans` (Nunito Sans) in the allowlist | Unused unless chosen |
| Theme | `look`: `classic` or `artisan`. Artisan styling is scoped to `[data-cp-look="artisan"]`. | `classic` |
| Header | `link_style`: text or icons (search, wishlist, account, cart icons with a live cart count) | text |
| Header | `show_search` and `show_wishlist` | off |
| Header | `mobile_menu`: wrap or drawer (a slide-down menu behind a Menu button on phones; a `<details>` element, so it needs no JavaScript) | wrap |
| Hero banner | `layout`: overlay or split (text beside a framed image) | overlay |
| Hero banner | `eyebrow` (small line above the heading); second button `button2_label` / `button2_url` | empty |
| Category grid | `style`: tiles or circles | tiles |
| New section: **Bento grid** (Layout) | Heading, eyebrow and up to 6 tiles. Each tile has an image, heading, text, link label and URL, size (small, wide, tall, large), background and text colour. Responsive: 4 columns, then 2, then 1. | New type: nothing uses it until it is added |
| Missing images | Under the artisan look, an image slot without an image keeps its frame (blank, neutral, same proportions, no broken-image icon). Classic look: unchanged. | classic |
| Storefront app pages | The bootstrap `branding` also carries background, text colour, fonts and look. Shop, product, cart and account pages use the store's fonts and background **only under the artisan look**. | classic |

The Flutter apps already skip unknown section types and ignore extra bootstrap fields. No app
change is needed.

## Step 2: the template (`backend/apps/builder/library.py`)

**Home page:**
1. announcement bar;
2. header (sticky; icon links with search and wishlist; drawer on phones);
3. split hero with eyebrow and two buttons;
4. category circles from the store's real top-level categories;
5. featured products;
6. artisan story (promotional banner, image left);
7. bento grid of 4 tiles;
8. best sellers;
9. craft values (4 columns);
10. testimonials;
11. newsletter (the existing real endpoint);
12. social gallery (4 image columns, **hidden on every device until the owner turns it on**);
13. footer.

**About, Contact and FAQ** pages are in the same style.

All images are blank, as the brief asks: no artwork, no stock photos. The template test is
changed so a template may ship without artwork; any artwork it does use must still live in its
own folder.

The gallery preview (`/templates/cozy-artisan/preview.jpg`) is a real screenshot of the template,
taken with the existing `shoot-template-previews.mjs`.

## Step 3: tests

- **Backend:**
  - the library has 9 templates, all valid and complete;
  - the new fields default correctly and old content validates unchanged;
  - the bento grid validates and refuses bad values.
- **Web unit tests:**
  - the new renderers (circles, split hero, bento, icon header, blank frames under the artisan
    look only);
  - the classic rendering is unchanged.
- **Playwright** (`template9.spec.ts`):
  - the template appears in the gallery with its preview and can be applied and published;
  - the storefront shows the artisan home with the store's real categories and products;
  - the phone drawer menu works;
  - no horizontal overflow at 1440, 1280, 768, 390 and 360 px;
  - blank image frames keep their size;
  - another store's data never appears.
- **Regression:**
  - the full backend, web and Flutter suites;
  - the full Playwright suite (includes `templates.spec.ts` for the other templates).

## Not built here (would be faked or needs its own phase)

| Asked for | Why not now | What it needs |
|---|---|---|
| Blog section, blog pages | The platform has no blog. A section with made-up posts would be fake data. | A blog module (model, admin, public API), then a "Latest posts" section |
| Quick view modal, three shop layouts (top bar, sticky sidebar, drawer), order-tracking timeline, recently viewed | These are shared app pages used by every store. Changing them is a storefront redesign, not a template. | A storefront phase: "layout options for catalog and product pages" |
| Header dropdown menus | The menu field is a flat list of links. | Nested menu items in the header schema |
| Countdown "weekly drop" band | It needs a real promotion end time. | A section that reads a live promotion (Phase 10 flash sales) |
