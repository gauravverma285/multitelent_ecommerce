# Phase 10 report — Marketing, analytics, POS, AI and production optimisation

Status date: 2026-12-01. Scope as planned in [phase-10-plan.md](phase-10-plan.md).

## Verification

| Area | Result |
| --- | --- |
| Backend | **339 tests pass** on PostgreSQL 17 under RLS (24 new for Phase 10), coverage 93%; ruff clean; no missing migrations; strict OpenAPI export and generated client in sync; `check --deploy` clean with production settings (deliberate exceptions documented in `config/settings/prod.py`) |
| Web | Typecheck, ESLint, unit tests (44) and production builds of admin and storefront |
| End-to-end | **67/67 Playwright tests pass, twice in a row**, locally after the CI fixes below (61 earlier + 6 new in `growth.spec.ts`) |
| Mobile | `dart format` (CI width) and `flutter analyze` clean; 34 unit and widget tests, including 4 new ones for the cart's discount code field |
| Performance | Query budgets on hot endpoints (no N+1; one found and fixed in the cart); a repeatable load-test script with a recorded local baseline (`docs/operations.md`) |

## Money rules

- **Discounts are computed only on the server:**
  - when the cart is priced;
  - again inside the checkout transaction, with the coupon row locked.

  The shopper only ever sends a code. If two shoppers race for the last use, the second checkout
  is refused with a clear message (test).
- **What was paid is recorded per line.** Each order line stores its share of the discount.
  Because of that, these all use what the customer actually paid:
  - return refunds;
  - the invoice (a discount row);
  - analytics;
  - marketplace commission and seller earnings (commission on net line totals, so discounts are
    shared with the seller).
- **A code that stops applying is never dropped silently** (expired, used up, or "first order"
  no longer true). Checkout stops and asks the shopper to remove it.
- **Cancelling an order gives the use back**, so the customer can use the code again.

## Delivered

**Coupons and promotions (§16).**
- Types:
  - percentage, with an optional maximum discount;
  - fixed amount;
  - free shipping;
  - buy X get Y (the cheapest units in each group are free, or discounted by a set percentage).
- Conditions:
  - selected categories (a parent category covers its sub-categories), products or sellers;
  - specific customers (staff enter emails, resolved to this store's customers);
  - first order only;
  - minimum cart amount;
  - total uses and uses per customer;
  - start and end time.
- **Automatic promotions** have no code. The best eligible one applies unless the shopper entered
  a code.
- **Flash sales** are automatic promotions with an end time and a sale badge on product cards and
  pages.
- Admin: Marketing → Coupons & promotions (list with status, uses and discount given; editor;
  orders that used each coupon). Coupons that were used can be paused but not deleted.
- Storefront: code field and discount lines in the cart and at checkout; the discount on the order
  page and the invoice.
- Customer app: code field and discount lines in the cart.

**Abandoned cart reminders.**
- Off by default; switched on under Marketing → Cart reminders.
- One email per idle cart. It goes only to signed-in customers with a verified email.
- Every email has an unsubscribe link. It opens a page with a button, so mail scanners that
  prefetch links can't unsubscribe anyone. The link is signed and works only on its own store.

**Analytics and reports.**
- Admin → Analytics, for any range up to 366 days, by day, week or month, in the store's
  timezone. It shows:
  - net and gross sales, orders, units, average order, discounts and refunds;
  - new, returning and walk-in customers;
  - a net-sales chart with hover and keyboard tooltips and a table view;
  - top products and categories;
  - channels (online or point of sale), payment methods and coupon performance.
- Every report exports as CSV. Spreadsheet-formula injection is neutralised (test).
- Permissions: `analytics.report.view` and `.export`.

**Point of sale (module `pos`, off until enabled).**
- Admin → Point of sale: choose the shop, scan a barcode or type a SKU or name, adjust
  quantities, optionally link a customer by email and apply a code. Totals come live from the
  server.
- Payment is recorded as cash (with change due), UPI or card. Card is taken on the terminal, and
  the screen tells staff never to type card numbers.
- A sale is an order with channel `pos`, delivered and paid immediately. Stock is reserved and
  committed at that shop only, in one transaction, so a shortage creates nothing (test).
- Prints an 80 mm receipt PDF.
- Returns and refunds use the normal order screens. In-store payments are refunded by hand,
  like cash on delivery.
- Marketplace seller products and bundles are not sold at the till.

**AI assistant (module `ai`, off until enabled).**
- Uses the official Anthropic SDK on the server only, with `claude-opus-5-5`.
- The answer is schema-constrained JSON. The server-side refusal fallback is enabled.
- In the product editor, "Draft with AI" suggests a description, an SEO title and an SEO
  description. Staff click "Use …" for what they want; nothing is saved or published by the AI.
- Privacy and safety:
  - only staff-written product data is sent (name, brand, category, attributes, options, current
    description). Never customer, order or account data (test);
  - the data goes inside tags the product text cannot close;
  - markup is stripped from answers and lengths are capped.
- The API key is an environment variable (`ANTHROPIC_API_KEY`); without it the editor says
  "not set up".
- Per-store daily limit, counted even when a call fails or is declined (test). Each call is
  audited with sizes only, never the text.
- **No real Anthropic API call was made:** the tests mock the client. Using it needs your API
  key.

**Production optimisation.**
- Query budgets (`tests/test_phase10_query_budgets.py`) check two things:
  - each list uses the same number of queries for 2 items as for 8;
  - it stays under a fixed limit (catalog 17, product page 19, cart 23, order lists 13).

  The cart had an N+1 (two image queries per line), now fixed. A new date index was added for
  analytics ranges.
- `gunicorn.conf.py`:
  - worker count from `WEB_CONCURRENCY`;
  - request and graceful timeouts;
  - worker recycling.
- `infra/nginx/prod.conf` (template, not deployed):
  - TLS and HSTS;
  - gzip;
  - a year of caching for content-hashed Next.js assets;
  - per-IP rate limits on sign-in and password endpoints and on the API;
  - body size and timeouts.
- `check --deploy` is clean. Optional Sentry error reporting (`SENTRY_DSN`), with no personal
  data sent.
- `scripts/loadtest.py`: a read-only load test reporting p50, p95 and p99 per endpoint. The local
  baseline is in [operations.md](operations.md), clearly marked as a development-machine figure.
- [operations.md](operations.md) runbook: services and scaling, configuration, release and
  migration order, backups with a monthly restore test (including an RLS check query), key
  rotation, connection budgeting, incidents.

## Bugs found and fixed during this phase

- **Lapsed codes and silent discount loss.** If the last use was taken between pricing and
  checkout, the order would have gone through without the discount and without telling the
  shopper. Checkout now refuses with the reason.
- **"First order" code at checkout.** The new order counted itself as a previous order and
  refused the code. The order being placed is now excluded.
- **AI usage not counted on failures.** Raising an error rolled back the request transaction,
  including the usage counter, for calls that were made (and paid for) but declined. Failures
  now return without rolling back.
- **Analytics date range.** The default end date used the UTC date, which in India before
  05:30 is yesterday, so today's sales were missing. It now uses the local date.
- **Cart N+1** (above).
- **Database connections ran out under load (latent since Phase 1).** `CONN_MAX_AGE=60` kept one
  connection per thread. Under the threaded dev server and ASGI workers that leaked until
  PostgreSQL refused new connections: CI showed pages without the store name and failed
  sign-ins. Connections now close per request (pool with PgBouncer in production).
- **Two test races** exposed by the slower, safer connection handling: a support-reply test typed
  before the form had cleared, and the two-factor test could hit its time limit before its
  cleanup, leaving two-factor on the shared admin and failing later suites. Both fixed.
- **Module switches had identical names.** With three optional modules, every button read "Turn on".
  Each switch now names its module ("Turn on Point of sale"), which also helps screen-reader users.
- **A Phase 9 test checked the wrong store host.** It tested "another store" against a host
  that doesn't exist, so it passed for the wrong reason. It now targets the real second store
  and asserts sign-in is refused (401).

## Known gaps (not marked as done)

- **Future marketing modules.** The brief lists loyalty points, referrals, gift cards, WhatsApp,
  SMS and push campaigns as future modules. None is built.
- **Response caching of public catalog reads** (in the plan) was not added. Product cards and
  pages carry live availability and live promotion badges, and a stale cache would show sold-out
  items as available or expired sales as live. Query budgets and indexes were done instead; a
  CDN or micro-cache can be added once staging measurements justify it.
- **Encryption key rotation** for `PAYMENT_ENCRYPTION_KEY` and `MFA_ENCRYPTION_KEY` needs a
  re-encryption command (not built; see operations.md).
- **The load-test numbers are from a development laptop** (Django dev server, DEBUG on). Staging
  measurements with the production images are still to do.
- **POS:**
  - no offline mode;
  - no cash-drawer or shift reconciliation;
  - no thermal-printer integration (the receipt is a PDF to print);
  - staff refund in-store payments by hand.
- **AI:** product copy only (no image alt text or translations). Not exercised against the live
  API (needs a key).
- **Tax breakdown** (GST lines on invoices) is still not done. Prices include tax, as in Phase 8.
- **Coupon codes in the seller app** are not shown (sellers see net amounts).
