# Phase 7 plan — Storefront and customer experience

Status: complete (2026-11-30). See [phase-7-report.md](phase-7-report.md). Decided autonomously per owner instruction.
Source: master prompt §12 "Customer Website and Mobile App". Cart, checkout, payments and orders
are **Phase 8** per the roadmap. Phase 7 builds everything a shopper does before the cart.

## Web storefront (Next.js, server-rendered)

| Area | Scope |
| --- | --- |
| Layout | Header built from the published theme (logo, colors, font), navigation from the category tree and published pages, search box, account and wishlist links, and a footer. Mobile menu. |
| Category pages | `/c/<slug>`: breadcrumb, sub-categories, product grid, filters (attribute filters from the API, price range, in-stock only), sort (newest, price, name), and pagination. Filter state lives in the URL, so it is shareable, back-button friendly and indexable. |
| Search | `/search?q=`: full-text search with the same filters and sorts; empty and no-result states. |
| Product page | `/p/<slug>`: gallery (variant images switch with the selection), variant selector with swatches (unavailable combinations disabled), price with compare-at, availability, specifications, bundle contents, subscription / made-to-order / personalisation notes, breadcrumb. "Add to cart" is shown but disabled with the note "Cart opens in Phase 8"; wishlist works. |
| Builder sections | Category grid, featured products (chosen products or a category), new arrivals and product carousel render live catalog data on the storefront and in the editor preview. Best sellers keeps its placeholder until there are orders (Phase 8). |
| SEO | Per-page title and description; canonical URLs; Open Graph tags; `Product` and `BreadcrumbList` JSON-LD; `sitemap.xml` and `robots.txt` per store host. |
| Performance | Server-side rendering with short revalidation for catalog pages, and responsive images. |

## Customer account (API + web)

| Area | Scope |
| --- | --- |
| Addresses | Address book: create, edit, delete, default shipping and billing. Indian address fields (PIN code, state) validated, with a country field for other markets. |
| Wishlist | Add or remove from product cards and pages; a wishlist page with availability. Tenant-isolated and customer-scoped. |
| Profile | Name, phone, password change (already in place), plus email verification status. |
| Recently viewed | Client-side only (local storage), never sent to the server. |

Reviews need verified purchases, so they move to Phase 8 together with orders, returns and order
tracking.

## Flutter customer app

The app loads branding, theme and enabled modules from `/store/bootstrap` (already in place) and
adds:

- **Home:** the published home page's sections rendered natively. Supported section types are
  rendered; unknown ones are skipped safely.
- **Categories:** browse the tree, product lists with filters and sort, and search.
- **Product detail:** variant selector, availability, images and specifications.
- **Wishlist and addresses:** for a signed-in customer.

Widget tests cover these screens, plus an integration test on the connected phone.

## Security

- Public catalog endpoints stay read-only. Wishlist and address endpoints require a customer
  session and are scoped to the signed-in customer and the store. Another customer's records
  return 404.
- No customer data is cached in shared or static output.
- JSON-LD and meta tags are built from plain text through React and Next's escaping. Nothing is
  rendered as HTML.

## Tests

- Backend: addresses and wishlist (validation, defaults, isolation between customers and stores),
  plus the sitemap.
- Web unit tests: URL filter state and the variant selection matrix.
- Playwright: browse a category, apply a filter and a sort, open a product, switch variants
  (images and availability update), search, add to the wishlist, manage addresses, check that the
  builder product sections show real products, and check the SEO tags.
- Flutter: widget tests and an on-device integration run.
