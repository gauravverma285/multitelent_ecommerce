# Template 9 (Cozy Artisan): components

Template 9 is **data plus opt-in options**: a spec in `backend/apps/builder/library.py`, rendered
by the one shared renderer in `web/packages/sections`. No component is specific to the template.
Every option below is off (or `classic`) by default, so the 8 older templates and every page a
store already saved render exactly as before.

## Theme

| Field | Values | Effect |
|---|---|---|
| `look` | `classic` (default), `artisan` | Written as `data-cp-look` on the page root and, on the storefront, on `<html>`. Artisan rules in `sections.css` and `globals.css` are scoped to it: soft card borders, eyebrow dashes, primary-coloured page titles, visible blank image frames, and theme fonts and background on app pages. |
| `heading_font` / `body_font` | new allowlisted font `nunito_sans` | Loaded from Google Fonts like the existing fonts. |

The storefront bootstrap (`GET /api/v1/store/bootstrap`, the `branding` object) now also returns
`background_color`, `text_color`, `heading_font`, `body_font` and `look` from the **published**
theme. The defaults match the old behaviour. `web/apps/storefront/src/lib/branding.ts`
(`lookOf`, `brandStyle`) turns them into CSS variables and a font stylesheet only for the artisan
look.

## Sections

| Section | New fields (default) | Rendering |
|---|---|---|
| Header | `link_style` text/icons (text), `show_search` (off), `show_wishlist` (off), `mobile_menu` wrap/drawer (wrap) | Icons are SVG and have `aria-label`s. The cart count is the live cart (`CartCount`, artisan look only) and is hidden at 0. The drawer is a `<details>` element (works without JavaScript) shown below 640 px of the page width. |
| Hero banner | `layout` overlay/split (overlay), `eyebrow`, `button2_label`, `button2_url` (empty) | Split: text on a soft panel beside an image frame. Stacks on phones, with the image first. |
| Category grid | `style` tiles/circles (tiles) | Circles: round frames with the store's real categories. With no image, the circle is a blank frame (no letter or placeholder). |
| **Bento grid** (new, Layout) | eyebrow, heading, text; up to 6 `tile` blocks (image, heading, text, label, url, size small/wide/tall/large, background_color, text_color) | 4-column grid, then 2 columns, then 1, by container width. URLs go through `safeHref`, colours through `safeColor`; the backend also rejects bad values. |
| Promotional banner, Columns | (none) | Image slots pass `frame`: with no image, a blank `.cp-blank` element. It is hidden under classic and shown as a neutral frame with the same proportions under artisan. |

Shared helpers in `components/util.tsx`:
- `Img frame` renders the blank frame (never a broken `<img>`);
- `Button secondary` is the second hero button.

## Template content (`cozy-artisan`)

| Page | Sections |
|---|---|
| Home | announcement bar, header (icons, search, wishlist, drawer), split hero, category circles, featured products, maker story, bento grid (4 tiles), best sellers, values band (4 columns), testimonials, newsletter, gallery (4 image columns, hidden on all devices until the owner turns it on), footer |
| About | header, split hero ("Our story"), rich-text story, studio banner, values (4 columns), and the rest of the standard About sections, footer |
| Contact | the existing contact sections in the same theme |
| Shipping & FAQ | the existing FAQ sections in the same theme |

Every image value is `""`. The owner uploads photos in the builder. Until then the slots are blank
frames.

## App pages (shop, product, cart, checkout, account, policies, 404)

These are the platform's shared pages. They are **not** rebuilt per template. Under the artisan
look they take the theme's background, text colour, fonts and primary-coloured headings. They
keep using the existing APIs:
- catalog;
- search;
- cart;
- checkout with the store's real payment providers;
- orders;
- wishlist;
- account, including account deletion.

## Editing

All of this goes through the existing builder:
- the section settings, block editor and theme editor are generated from the schema in
  `apps/builder/sections.py` and `content.py`, so the new fields and the Bento grid appear there
  automatically;
- presets stay fully editable: sections can be reordered, hidden or removed, and new ones added
  from the library.

The Flutter customer app renders the sections it knows and skips the Bento grid. It ignores the
new bootstrap fields.
