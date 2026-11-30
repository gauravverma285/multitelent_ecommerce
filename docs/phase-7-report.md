# Phase 7 report — Storefront and customer experience

Status date: 2026-11-30. Scope as planned in [phase-7-plan.md](phase-7-plan.md).

## Verification

| Area | Result |
| --- | --- |
| Backend | **285 tests pass** on PostgreSQL 17 under RLS (14 new for Phase 7), coverage 93%; ruff clean; no missing migrations; strict OpenAPI export and generated client in sync |
| Web | Typecheck, ESLint, unit tests (44, including URL filter state, variant selection and the catalog renderer), production builds |
| End-to-end | **47/47 Playwright tests pass, twice in a row** (41 earlier + 6 new in `shopping.spec.ts`) |
| Mobile | `dart format` (CI width) clean, `flutter analyze` clean, unit and widget tests (22). The **on-device integration suite passes 3 times in a row on the connected phone** against the live backend, including a new browse → search → product flow. |
| CI | The Phase 6 e2e job, which had failed on the CI runner, now passes there (41/41) after the CI warm-up fix. |

## Delivered

**Web storefront** (server-rendered; works without JavaScript except for the interactive parts)
- **Store shell:** header with logo, store name, a search box (a plain GET form) and top-level
  category navigation. Account and wishlist links are a small client-side piece. The footer has
  quick links.
- **Category pages** (`/c/<slug>`):
  - Breadcrumb, sub-category chips, a product grid, and pagination.
  - Filters from the category's filterable attributes, including variant options and swatches,
    plus price range and in-stock only.
  - Sort options are links.
  - Filters live in the URL, so they can be shared and survive the back button. Only known,
    well-formed keys are passed to the API.
- **Search** (`/search?q=`): the same grid, filters and sorts. Search pages are `noindex`.
- **Product page** (`/p/<slug>`):
  - Gallery; variant images come first when a variant is selected.
  - Variant chooser with swatches. Sold-out options are struck through, and impossible
    combinations are disabled. Choosing an option jumps to a valid combination.
  - Price with compare-at price, and live availability.
  - Specifications, bundle contents, and notes for subscription, made-to-order, personalisation
    and downloadable products.
  - "Add to cart" is present but disabled until Phase 8.
- **SEO:**
  - Titles, descriptions, canonical URLs and Open Graph tags.
  - Structured data: JSON-LD `Product` with one `Offer` per variant (schema.org availability),
    and `BreadcrumbList` on category and product pages.
  - `sitemap.xml` and `robots.txt` per store host. Account, wishlist, search and API paths are
    disallowed.
- **Builder catalog sections:**
  - Featured, new arrivals and carousel show live products. Featured can hand-pick product
    addresses (kept in the merchant's order) or take them from a category.
  - The category grid shows top-level categories automatically.
  - The editor preview runs the same queries (shared `catalogQueries`), so it shows what shoppers
    will see.
  - Best sellers keeps a placeholder until there are orders (Phase 8).
  - The section types moved to version 2 with upgraders. Existing pages render unchanged; old
    category grids stay manual.
- **Customer account:** an address book (Indian PIN code, state list, mobile-number normalisation
  to `+91…`; other countries supported), default addresses, and a wishlist.

**API (backend)**
- **`apps.customers`:** `Address` and `WishlistItem`. Both use RLS plus cross-tenant triggers and
  are scoped to the signed-in customer. Another customer's records return 404.
- Store endpoints:
  - `account/addresses` and `account/wishlist`.
  - `geo/indian-states`.
  - `sitemap`: published pages, visible categories and active products only.
- Public product list additions:
  - `slugs` (hand-picked, ordered) and `in_stock` filters.
  - Its schema now declares the paginated response the endpoint actually returns.

**Flutter customer app**
- `commerce_core` gains catalog and account models, repositories and providers, plus Indian price
  formatting. The section query rules are the same as the web renderer's, and unit tests check
  that.
- **Home:** renders the published builder page natively: announcement, hero, promotion, rich text,
  product sections and category grid. Unknown or newer section types are skipped safely.
- **Screens:** categories tree, category and search lists (sort and in-stock filter), and a product
  page with variant chips, price and availability. Wishlist and addresses require sign-in (router
  guard).

## Security notes

- Customer data endpoints require the customer realm. Staff tokens and other stores' tokens are
  refused, and every query is filtered by the signed-in customer.
- The JSON-LD `<script>` is the only place `dangerouslySetInnerHTML` is used. The data is
  `JSON.stringify` output with `<` escaped, so it can never close the tag. All other output goes
  through React's escaping.
- Recently viewed was not built (it was planned as client-only); see Known gaps.

## Found and fixed during Phase 7

- **Phase 6 e2e failure on CI.** Job logs need authentication, so the cause was inferred: `next dev`
  compiles each route on first visit, and the inventory tests opened many new routes within the
  60-second test limit.
  - CI now warms up every route before the suite and allows 150 s per test on CI.
  - It also reports failures as public annotations.
  - Result: green on CI.
- **The public product list's schema said "array"** while the endpoint returns a paginated object.
  The TypeScript compiler caught it. The schema is fixed (explicit `operationId`).
- **Device test robustness.**
  - The wrong-password test used the real `owner@demo.test`, so repeated runs tripped the
    (intended) account lockout. It now uses a fresh address each run.
  - The sign-out tap could land under the on-screen keyboard. The test now closes the keyboard
    and scrolls the button into view.
- **Tests adjusted for the new storefront:**
  - The integration tests recognise the store by its app-bar title, since the home is now the
    published builder page.
  - The e2e test waits for client-side navigation before using the next page's links.
- **The local drive filled up during verification (E: at 100%).** I removed only my own
  regenerable build output (`flutter clean`) and re-ran everything. The drive is still about
  96% full; see below.

## Known gaps

- Cart, checkout, orders, reviews, returns and order tracking are Phase 8. The "Add to cart"
  button is disabled with a "coming soon" note.
- "Recently viewed" was not built.
- On small screens the web header wraps: the search goes full width and the category bar scrolls
  sideways. There is no hamburger menu.
- The `in_stock` filter computes availability in Python per request. That is fine for current
  catalog sizes; at scale it should move to a denormalised flag.
- Builder product sections take product addresses as comma-separated text. A visual product picker
  would be friendlier.
- The Flutter app renders a subset of section types (the others are skipped). Wishlist toggling
  lives on the product screen; there is no wishlist button on cards.
