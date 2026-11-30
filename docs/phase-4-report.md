# Phase 4 report — Page builder, themes, media and templates

Status date: 2026-11-30. Scope as planned in [phase-4-plan.md](phase-4-plan.md).

## Verification

| Area | Result |
| --- | --- |
| Backend | **215 tests pass** on PostgreSQL 17 under RLS (48 for Phase 4), coverage 94% overall, 92% for `apps.builder`; ruff clean; no missing migrations; OpenAPI export and generated client in sync |
| Web | Typecheck, ESLint, unit tests (30, including 10 renderer tests in `@platform/sections`), production builds of admin and storefront |
| End-to-end | **32/32 Playwright tests pass, twice in a row** (26 earlier + 6 new in `builder.spec.ts`) |

## Delivered

**Store admin, "Online store"**
- Pages list: home and custom pages (slug, SEO title and description), duplicate, unpublish, delete.
- Editor: section library, drag-and-drop reordering with mouse and keyboard (dnd-kit), duplicate,
  hide, delete, nested blocks for columns. Settings, style and responsive panels are generated
  from the server schema.
- The draft autosaves with optimistic concurrency. A second window gets a conflict notice instead
  of silently overwriting the draft.
- Desktop, tablet and mobile preview, using the same renderer as the storefront (container queries).
- Publish, version history, restore into the draft, and scheduled publishing (Celery beat runs every minute).
- Theme: colors, allowlisted fonts, radius and button style, with a draft, a live preview and publishing.
- Media library: image upload (type and size checked, re-encoded by Pillow, stored under a
  per-tenant prefix).
- Templates: a store applies a published template to its **drafts only**. The live site does not
  change until the owner publishes, and the previous drafts are kept as backup versions.
- Newsletter subscribers list.

**Console**: Templates (JSON editor with server validation, starter content, publish and
unpublish, with the version bumped on every content change). Section types can be turned off
platform-wide.

**Storefront**: Renders the published home and `/pages/<slug>` with the published theme. Before
anything is published, the "being set up" page shows instead. Account pages moved into an
`(account)` route group that keeps the site header.

**Shared renderer**: The `@platform/sections` package renders all 18 section types. The admin
preview and the storefront use the same code.

## Security rules and their tests

| Rule | Tests |
| --- | --- |
| No HTML or JS injection: text is plain and escaped by React; there is no `dangerouslySetInnerHTML` | backend field cleaning; renderer escape test |
| Links allow only `/…` and `http(s)`; `javascript:` and protocol-relative links are refused | URL cleaner tests; renderer `safeHref` test |
| Videos are allowlisted (YouTube, Vimeo, https MP4) and embedded via `youtube-nocookie` | Video cleaner, idempotency and malformed-value tests; renderer test |
| Theme colors must be hex; invalid values fall back | theme validation; renderer `themeVars` test |
| Images are re-encoded, size-limited and type-checked | media upload validation |
| Tenant isolation: pages, versions, theme, media and subscribers are under RLS | cross-tenant 404 tests |
| Template updates never overwrite store content | template lifecycle test |
| Disabled section types cannot be saved or published | platform toggle test |
| Permissions `builder.*` (store) and `platform.template.*` (console) | builder permission tests |

## Found and fixed during Phase 4

- **Publishing a page with a video failed** (live run). Saving stored the link in canonical form
  (`youtube:<id>`), but publish re-validates the draft and the video cleaner rejected its own
  canonical form. The cleaner now accepts canonical values and re-checks them. Regression tests
  cover idempotency for every section type and the save-then-publish API path.
- **A failed publish was silent in the editor.** The editor now shows "Not published" with the
  reason, or a confirmation when publishing succeeds.
- Earlier in the phase:
  - Multipart uploads sent a JSON `Content-Type`; the HTTP client now lets the browser set it.
  - Slug conflicts surfaced as 400 instead of 409.
  - An empty `api/` package shadowed `api.py`.
- The Phase 1 storefront test assumed the placeholder home page. It now checks the store identity
  through the page title, which holds whether or not a builder page is published.

## Known gaps

- Product-driven sections (featured, best sellers, new arrivals, carousel, category grid) show
  placeholders in the editor and are hidden on the storefront until the catalog exists (Phase 5/7).
- Images are stored as uploaded after re-encoding; resized variants and a CDN arrive with the catalog.
- mypy is not part of the CI gate and reports existing typing errors; ruff and the test suite are
  the enforced checks.
- Playwright in CI remains non-blocking (Phase 1 decision).
