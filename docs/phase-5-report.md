# Phase 5 report — Categories, attributes and product management

Status date: 2026-11-30. Scope as planned in [phase-5-plan.md](phase-5-plan.md).

## Verification

| Area | Result |
| --- | --- |
| Backend | **256 tests pass** on PostgreSQL 17 under RLS (41 new for Phase 5), coverage 93% overall; ruff clean; no missing migrations; OpenAPI export (strict, no warnings) and the generated client are in sync |
| Web | Typecheck, ESLint, unit tests (36, including 6 for the product editor model), production builds |
| End-to-end | **37/37 Playwright tests pass, twice in a row** (32 earlier + 5 new in `catalog.spec.ts`) |

## Delivered

**Backend (`apps.catalog`)**
- **Categories.** Unlimited depth, using a materialised path. Each category has a slug, image,
  SEO fields and a visibility flag. Categories can be reparented: the whole subtree moves in one
  transaction and cycles are refused. Siblings can be reordered, and deletion is refused while a
  category has children or is a product's main category.
- **Attributes.** All 11 types from the brief (text, number, dropdown, multi-select, yes/no,
  date, image, file (PDF), color, measurement with units, range). Each has these settings:
  required, searchable, filterable, variant, specification, default value, and "all products".
  Values are validated per type into one canonical form, and validation is idempotent. Attributes
  assigned to a category are inherited by its sub-categories. Options in use, and attributes in
  use, cannot be removed.
- **Products.** Simple, variable or bundle; physical, digital or service. Optional flags:
  downloadable, subscription (interval, count, cycles), customizable (buyer input fields) and made
  to order (lead time). Status is draft, active or archived. Each product has a main category plus
  additional ones, ordered images with alt text, and SEO fields. Price range and full-text search
  are kept up to date.
- **Variants.** Every variant has its own SKU (unique per store, case-insensitive), barcode,
  price, compare-at price, cost, weight, images and options. The variant-matrix endpoint generates
  combinations, capped at 100. Saving a product replaces its variants atomically, and SKUs can be
  swapped between a product's own variants in one save.
- **Bundles.** Items are a variant plus a quantity. A bundle cannot contain a bundle, and a variant
  used in a bundle cannot be deleted.
- **Files.**
  - Downloadable deliverables are stored privately. Staff download them through the API; they never
    have a public URL.
  - PDF documents for "file" attributes are checked by content (`%PDF-`), not by name.
- **Admin operations.** Duplicate, and bulk activate / draft / archive / delete.
- **Plan limits.** `max_products` is enforced. Plan usage now reports real product counts and
  storage.
- **Public API.**
  - Visibility:
    - Only active products in visible categories are returned.
    - Hiding a category hides its whole subtree.
  - Product list:
    - Filtering by category (including sub-categories).
    - Attribute filters (`f.<code>`, including variant options).
    - Price range, full-text search plus exact-SKU search, sorting and pagination.
  - Category and product detail:
    - Category detail includes the breadcrumb and the available filters.
    - Product detail includes specifications, variant options with swatches and bundle contents.
  - Cost and barcode are never exposed.

**Store admin.** Products, Categories and Attributes screens (catalog tabs and nav, each shown
only with its permission):
- A product list with search, status and category filters, selection and bulk actions.
- A product editor:
  - Attribute fields come from the product's categories, with a control matched to each type.
  - Variable products get a variant generator and an editable variants table; bundles get an item
    picker.
  - Also: images and per-variant images, subscription, made-to-order and personalisation options,
    private files, and SEO fields.
  - Server field errors appear next to the field they belong to.
- A category tree with move up / down, a parent picker that excludes the category's own subtree,
  an image and attribute assignment.
- An attribute editor with options and swatches. Settings the type doesn't support are disabled,
  with an explanation.

## Security rules and their tests

| Rule | Tests |
| --- | --- |
| Tenant isolation: RLS on all 12 catalog tables | other store's products and categories return 404 or are invisible; references to another store's category or variant are refused |
| DB-level integrity | triggers refuse cross-tenant references even with RLS bypassed, and refuse category cycles even through raw queries |
| Plain values only, typed and canonical | per-type validation tests, including control characters, NaN or huge numbers, bad colors and foreign asset ids |
| Permissions and data scope | staff with `own` scope see and edit only their products; activating or archiving needs `catalog.product.publish`; deleting needs `catalog.product.delete` |
| Private deliverables | no URL in any response; the download goes through an authorised endpoint |
| Public API never leaks internals | drafts return 404; cost and barcode absent |
| Plan limits | `max_products` on create and duplicate |

## Found and fixed during Phase 5

- An image used by a product could not be deleted from the media library, and the attempt
  surfaced as a server error. It now returns 409 with an explanation.
- The request serializers rejected blank values before the service could report field-level
  errors. For example, a blank SKU produced a nested error the editor could not show next to the
  field. Blank values now reach the service, which reports them per field. A regression test
  covers this.
- Single-line attribute text containing tabs was refused. Whitespace is now collapsed instead.

## Changes to the plan

- Connecting the builder's product sections to catalog data moved to Phase 7 (storefront). Product
  cards need product pages to link to. The public API they will use ships in this phase.
- Categories are reordered with accessible move up / down and parent controls, not drag-and-drop
  on a tree.

## Known gaps

- Stock quantities, warehouses and availability are Phase 6. Variants record only whether they
  track inventory.
- Customers receive downloadable files after purchase (Phase 8). Buyer personalisation values are
  validated at checkout (Phase 8).
- No CSV import / export yet.
- Seller-owned products are Phase 9.
- mypy is not part of the CI gate. Playwright in CI remains non-blocking.
