# Phase 5 plan — Categories, attributes and product management

Status: complete (2026-11-30). See [phase-5-report.md](phase-5-report.md). Decided autonomously per owner instruction.
Source: master prompt §8 "Dynamic Category & Product Engine".

## Scope

| Area | Scope |
| --- | --- |
| Categories | Unlimited depth per tenant. Each has a parent, a sibling position, a slug, a description, an image, SEO fields and an active flag. Move or reorder without creating cycles. Attributes are assigned per category and inherited down the tree. |
| Attributes | Types: text, number, dropdown, multi-select, boolean, date, image, file, color, measurement (value + allowed unit), range (min–max). Flags: required, searchable, filterable, variant, specification, default value. Dropdown and multi-select options are ordered and can have a color swatch. |
| Products | Structure: `simple`, `variable` or `bundle`. Fulfilment: `physical`, `digital` or `service`. Optional flags: downloadable (private files), subscription (interval + count), customizable (buyer input fields), made to order (lead time). Status: draft, active or archived. One primary category plus additional ones. SEO, ordered media, specifications. |
| Variants | Every product has at least one variant; a simple product has exactly one. Each variant has its own SKU (unique per tenant), barcode, price, compare-at price, cost, weight, images and variant-attribute values. A generator builds the combinations of the selected options (capped at 100). |
| Bundles | Items are (variant, quantity). The bundle's price is set explicitly. A bundle cannot contain a bundle. |
| Admin UI | Category tree (move up / down and move to another parent; buttons, so it works by keyboard), attributes with options, a product list (search, filters, bulk status and delete), and a product editor (general, media, attributes generated from definitions, variants table, bundle items, files, SEO). |
| Public API | Category tree, product list (category including descendants, attribute filters, price range, full-text search, sort), and product detail by slug. Only active products in active categories are returned. |
| Plan limits | `max_products` is enforced on create and duplicate. Usage reports real counts. Storage usage counts media bytes. |

Moved to **Phase 7**: connecting the builder's product sections (category grid, featured, new
arrivals, carousel) to catalog data. Product cards need product pages to link to, and those are
built in Phase 7 (storefront). The public catalog API they will use ships here.

Attribute rules that keep filtering and variants consistent:
- Only dropdown attributes can be variant attributes. Use an option swatch for color variants.
- Filterable attributes can be dropdown, multi-select, boolean or number.
- Searchable attributes can be text, dropdown or multi-select.
- An attribute applies to a product when it is assigned to one of the product's categories (or
  their ancestors) or is marked "all products".
- A "file" attribute holds a public PDF document, for example a datasheet.

Stock quantities, warehouses and availability are **Phase 6**. In Phase 5 a variant only records
whether it tracks inventory. The storefront product pages with cart are Phase 7. Seller-owned
products are Phase 9.

## Data model (app `apps.catalog`, all tenant-scoped with FORCEd RLS)

- `Category(parent, name, slug, position, path, depth, …)`. `path` is a materialised id path, so
  descendant queries are a prefix match. Moves rewrite the subtree paths in one transaction, and a
  DB trigger rejects cycles and cross-tenant parents.
- `Attribute(code, name, type, unit_choices, flags…, default)`, `AttributeOption(attribute, value,
  label, swatch, position)` and `CategoryAttribute(category, attribute, position)`.
- `Product(type, fulfilment, flags, status, name, slug, description (plain text with paragraphs),
  primary_category, categories (M2M), attributes JSON (typed, validated), search_vector,
  created_by)`.
- `ProductVariant(product, sku, barcode, price, compare_at_price, cost, weight_grams, options
  JSON, position, is_default, track_inventory)`.
- `ProductMedia(product, variant?, asset, position, alt)`. This reuses `builder.MediaAsset`.
- `ProductFile(product, file in private storage, name, size)`. It is never served publicly and is
  delivered after purchase in Phase 8.
- `BundleItem(bundle, variant, quantity)` and `CustomizationField(product, label, type, required,
  max_length)`.

Attribute values are validated against their definitions by type. Unknown codes, wrong types,
out-of-range values and missing required values are rejected. Filterable values are indexed
(GIN on the JSON). Money uses `Decimal(12,2)` in the tenant's currency.

## Permissions (dynamic RBAC)

`catalog.category.{view,create,edit,delete}`, `catalog.attribute.{view,create,edit,delete}` and
`catalog.product.{view,create,edit,delete,publish}`. Products support the `own` data scope
(`created_by`). The core module is `catalog`.

## Security and integrity

- Tenant isolation through RLS on every table. Cross-tenant references (category parent, product
  category, bundle item, media asset) are rejected by DB triggers as well as by services.
- Text is plain text only, URLs and images reuse the builder validators, and nothing is rendered
  as HTML.
- Downloadable files use private storage, so no public URL is ever returned.
- SKU uniqueness and slug uniqueness are enforced by per-tenant DB constraints.

## Tests

- Backend: validation per attribute type, tree moves and cycle refusal, inheritance, the variant
  generator, the bundle rules, plan limits, data scope `own`, tenant isolation for every model and
  endpoint, and public filters and search.
- Web: unit tests for the attribute form model and the variant matrix.
- Playwright: build a category tree and attributes, create a variable product with generated
  variants, publish it, see it through the public API and in a builder product section, and run
  bulk archive.
