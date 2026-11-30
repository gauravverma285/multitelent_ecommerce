# Phase 10 plan — Marketing, analytics, POS, AI and production optimization

Status: complete (2026-12-01), see [phase-10-report.md](phase-10-report.md). Decided autonomously per owner instruction.

Sources: master prompt §19 (Phase 10), §16 "Coupons & Marketing", §17 "Additional Modules" (POS,
analytics, reports, AI assistance; *"All optional modules must use feature flags"*), §10 (manual
orders), §20 rules.

## Principles

- **Feature flags.**
  - Coupons are part of the core orders module, because every store needs discounts.
  - POS and AI assistance are new optional modules (`pos`, `ai`). They are off until the store
    enables them, and their plan must include them.
  - Analytics is core and read-only.
- **The server decides money.**
  - Discounts are computed only on the server, from the live cart, at pricing time and again
    inside the checkout transaction, under row locks for usage limits.
  - The client only ever sends a code.
- **Discounts are snapshots.** Each order line records its share of the discount, so refunds,
  returns, invoices and marketplace commission all use what the customer actually paid.
- **No personal data to AI.** Only product data written by staff (name, attributes, category) is
  sent to the model provider. The API key stays on the server (environment), and every AI call is
  audited and rate-limited per store.
- **No deployment.** Production optimisation means configuration, measurements and documentation.
  Nothing is deployed without approval.

## Scope

| Area | Scope |
| --- | --- |
| Coupons (§16) | Types: percentage, fixed amount, free shipping, buy X get Y. Conditions: first order only, specific categories / products / sellers, specific customers, minimum cart amount, maximum discount, total and per-customer usage limits, start / expiry dates, auto-apply (no code). One coupon per order; auto-apply chooses the best eligible offer unless the customer entered a code. Admin CRUD, usage history. Storefront and customer app: apply / remove a code in the cart, discount shown in cart, checkout, order, invoice. |
| Flash sales | Built on coupons: a scheduled, auto-applied promotion for chosen products or categories, shown as a sale badge with an end time on product cards. |
| Abandoned cart recovery | Store setting (off by default): one reminder email to signed-in customers whose cart has been idle for N hours, with a link back to the cart. Not sent to customers who unsubscribed (a one-click unsubscribe link is in the email). |
| Analytics and reports | Store dashboard: sales, orders, average order value, discounts, refunds, by day, week or month over a date range; top products and categories; new vs returning customers; payment method split; coupon performance; POS vs online. CSV export of every report. Permission-gated (`analytics.report.view`, `.export`). |
| POS (module `pos`) | Admin POS screen for staff at a store location: search or scan products, cart, optional customer (phone / email), discount code, payment recorded as cash, UPI or card (terminal outside the system: no card data), change due. The order is created as channel `pos`, delivered immediately, with stock committed from that location. 80 mm receipt PDF. Also covers **manual orders** (§10) as a `pos`-channel order with delivery. |
| AI assistance (module `ai`) | In the product editor: draft a description and SEO title / meta description from the product's name, attributes and category. Staff review before saving; nothing is published automatically. Provider: Anthropic API (`ANTHROPIC_API_KEY` env, server-side only). Disabled (with a clear message) when the key is not set. Per-store daily limit, audited. |
| Production optimisation | Query budgets (tests that pin the number of SQL queries on hot endpoints), index review of hot filters, per-tenant caching of public catalog reads with invalidation on change, gzip and static caching in Nginx, Gunicorn worker config, `manage.py check --deploy` clean, structured JSON logs and optional Sentry (env), a repeatable load test with recorded numbers, and an operations runbook (backups and restore, key rotation, scaling). |

## Out of scope (listed as gaps in the report)

The brief marks loyalty points, referral, gift cards, WhatsApp, SMS and push campaigns as
"future marketing modules". They are not built here, and the report says so.

## Tests

- **Coupon engine.** Each type and condition, the cap and minimum amount, rounding, allocation to
  lines, the best auto-apply offer, expiry, and limits under concurrency (two checkouts racing for
  the last use). Refunds and returns use the discounted amounts, and marketplace commission uses
  net line totals.
- **Isolation.** Codes are per store, and a customer-specific coupon is invisible to other
  customers.
- **POS.** Stock is taken from the chosen location, the order is immediately delivered or paid, the
  receipt is a PDF, the module is gated, and permissions are enforced.
- **Analytics.** Totals match the orders, and the date range and timezone are respected.
- **AI.** The provider is mocked. The prompt contains no customer data, and the module is gated.
  The limit and the "not configured" state are tested.
- **Query budgets** on the storefront and admin list endpoints.
- **Playwright.** Coupon created → applied in the cart → order shows the discount; POS sale →
  receipt; analytics shows the sale; flash sale badge.
- **Flutter.** Coupon field in the customer app cart (widget tests).
