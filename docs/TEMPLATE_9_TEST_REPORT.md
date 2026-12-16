# Template 9 (Cozy Artisan): test report

Date: 2026-12-16. Everything ran locally against the dev stack:
- Postgres;
- Django on 127.0.0.1:8000;
- storefront on :3000;
- admin on :3001.

Nothing was deployed and no production data was touched.

## Results

| Suite | Command | Result |
|---|---|---|
| Backend (pytest) | `pytest -q` | **424 passed** (419 before plus the 5 new `test_template9.py` tests) |
| Backend lint | `ruff check .` and `ruff format --check .` | clean |
| OpenAPI and client | `export_openapi.sh` and `api-client generate` | regenerated; the bootstrap `branding` has 5 new fields |
| Web typecheck and lint | `pnpm -r --filter "@platform/*" typecheck` / `lint` | clean (6 packages) |
| Web unit tests | `pnpm -r --filter "@platform/*" test` | **63 passed** (api-client 5, sections 28, admin 18, storefront 12) |
| Flutter | `flutter analyze` (3 packages) and `flutter test` | no issues; **57 passed** (24, 23, 10); the apps are unchanged |
| Playwright `template9.spec.ts` | `npx playwright test tests/template9.spec.ts` | **2 passed** |
| Playwright full suite | `npx playwright test` | **77 passed, twice in a row** (8.3 min and 8.2 min), including `templates.spec.ts` for the 8 older templates |

## What the new tests check

**Backend (`backend/tests/test_template9.py`, plus the updated `test_store_templates.py` and
`test_phase4_builder.py`):**
- the library has 9 valid and complete templates;
- Cozy Artisan ships no images: every image value is empty, and no file is referenced;
- content saved before this change validates and gets default (classic) behaviour;
- the theme rejects unknown looks and fonts;
- the bento grid validates and refuses bad input: unknown size, `javascript:` URL, a non-hex colour, a 7th tile, a block of the wrong type;
- applying and publishing puts the look and fonts in the bootstrap of the store that applied it, and another store's bootstrap is unchanged (tenant isolation).

**Web unit (`web/packages/sections/src/template9.test.tsx`, `storefront/src/lib/branding.test.ts`):**
- split hero, eyebrow and second button;
- category circles with blank frames;
- the bento grid, including unsafe URLs and colours dropped;
- the icon header with accessible names and the live cart count;
- the drawer menu;
- blank frames visible only under the artisan look;
- the classic header and hero markup unchanged;
- `lookOf` and `brandStyle` change nothing for classic stores and reject bad colours.

**Playwright (`web/e2e/tests/template9.spec.ts`):**
- the demo store previews Cozy Artisan with its own real products, and no template artwork is loaded;
- the second store applies it, the Bento grid shows as an editable section in the builder, then it publishes the home page and theme (Look = Artisan);
- at **1440, 1280, 768, 390 and 360 px**:
  - the storefront shows the artisan look;
  - there is no horizontal overflow;
  - the blank hero frame keeps its size, and no `<img>` points at template artwork;
  - phones get a working drawer menu;
  - the bento tiles show on wider screens;
- app pages (search) carry the artisan look;
- the demo store is unaffected.

## Manual visual check

Screenshots from the admin live preview, at desktop size and with the demo catalog, and from the
published second store (390 px home, 1440 px search):
- the split hero, category circles, product cards and bento tiles render as planned;
- the values band, testimonials, newsletter and footer are correct;
- blank frames are neutral beige blocks with no icon or text;
- the app pages use the cream background, brown headings and the theme fonts.

The preview image `web/apps/storefront/public/templates/cozy-artisan/preview.jpg` is a real
screenshot of the template.

## Known limits (not defects)

- The second store has no products, so on its live home the product and category sections are
  hidden. This is existing behaviour for every template.
- On phones, testimonials show two narrow columns. This is the existing testimonials section,
  unchanged for all templates.
- Not built (see the plan): blog, quick view, alternative shop layouts, tracking timeline, header
  dropdowns and the countdown band.
