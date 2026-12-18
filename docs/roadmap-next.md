# Next roadmap — Phases 11 to 16

Status: **Phase 11 done** (2026-12-15, see [phase-11-report.md](phase-11-report.md)); **Phase 16 done** (deployed 2026-12-16, see [phase-16-report.md](phase-16-report.md)); **Phase 12 done** (deployed 2026-12-17, see [phase-12-report.md](phase-12-report.md)); **Phase 13 done** (deployed 2026-12-18, see [phase-13-report.md](phase-13-report.md); drivers not yet verified with live keys); Phases 14–15 planned (written 2026-12-01). Phases 1–10 of the original brief are
complete; their reports list what was deferred. This document collects every remaining item into
future phases so nothing is lost. Each phase follows the same process as before:
1. write `docs/phase-N-plan.md`;
2. build;
3. test (backend, web, Flutter, Playwright twice);
4. write `docs/phase-N-report.md`;
5. commit, push and get CI green.

The rules from the brief still apply:
- no deployment without approval;
- never mark incomplete features as done;
- optional modules use feature flags and stay off until a store enables them;
- tenant isolation everywhere.

## Overview

| Phase | Theme | Needs from the owner | Depends on |
| --- | --- | --- | --- |
| 11 | Customer essentials: push notifications, in-app payment, guest checkout, GST invoices, product CSV | Firebase project; GSTIN details per store | none |
| 12 | Order and operations completeness | none | 11 (notifications) |
| 13 | Integrations: live payments, couriers, payouts, webhooks and public API, SMS / WhatsApp | Razorpay, RazorpayX, courier, SMS / WhatsApp provider accounts | 11 |
| 14 | Marketing growth | Email / SMS / WhatsApp provider (from 13) | 13 |
| 15 | Internationalisation and catalog extensions | Languages and currencies to support | none |
| 16 | Production launch | Hosting account, domain, app-store accounts, **approval to deploy** | can start any time; must finish before going live |

Suggested order: **11 → 16 (launch) → 12 → 13 → 14 → 15**. Phase 16 can also run alongside the
others; a store can go live after 11 + 16 if the missing features are acceptable for launch.

---

## Phase 11 — Customer essentials

Goal: close the gaps a real shopper or store owner would notice first.

| Item | Scope | Notes |
| --- | --- | --- |
| Push notifications (FCM) | Device token registration per app and realm. Customer app: order status changes, delivery, return updates. Seller app: new order to accept, payout recorded. A notification preferences screen. Sent from Celery tasks; tokens removed when FCM reports them invalid. | Needs a Firebase project (Android first; iOS needs an Apple developer account). Brief §2 (mobile) and §12 ("receive notifications"). |
| Online payment in the customer app | Native Razorpay checkout SDK in Flutter. Same server-side signature verification as the web; the simulator stays for development. | Phase 8 gap. |
| Guest checkout | Order without an account (email + phone + address); the order is viewed through a signed link emailed to the guest; optional "create an account" after ordering. Coupons with customer conditions still need sign-in. | Phase 8 gap. Mind abuse limits (rate limits, COD caps for guests). |
| GST tax engine and invoices | Per-store GSTIN and state; HSN / SAC code and GST rate per product or category; CGST + SGST vs IGST by place of supply; tax lines on invoices (tax-inclusive prices kept, tax shown separately); tax in analytics and CSV. | Phase 8 / 10 gap. An accountant should confirm invoice format and rounding before release. |
| Product CSV import / export | Export products with variants, prices and attributes; import with a dry-run preview, row-level errors, and create or update by SKU; runs in the background for large files. | Phase 5 gap. Brief §14 lists "Import" and "Export" permissions. |
| Personalisation in the app cart | Customisation inputs (text, choice) in the Flutter product page and cart, as on the web. | Phase 8 gap. |

Tests:
- push sending with a mocked FCM client;
- signature checks for in-app payment;
- guest order access only with the signed link;
- GST calculations (intra-state vs inter-state, rounding);
- CSV round trip (export, re-import, no changes) and error rows;
- Playwright: guest checkout and CSV import.

---

## Phase 12 — Order and operations completeness

**Done and deployed 2026-12-17**: see [phase-12-report.md](phase-12-report.md) for what was built and the remaining gaps (offline POS, ESC/POS printing, exchanges in the customer app, count sheets for seller staff).

| Item | Scope |
| --- | --- |
| Manual orders | Staff create an order for a customer (phone or email orders) with delivery, choosing payment: COD, payment link (Razorpay) or "paid offline". Reuses the checkout service and stock reservations. |
| Exchanges | Return-and-replace in one flow: the replacement order is reserved first, and the price difference is charged or refunded. |
| Partial payments | Advance plus balance (e.g. custom or made-to-order items): payment schedule on the order, balance due before dispatch or on delivery. |
| Multi-seller partial refunds | When one seller rejects in a multi-seller order, refund that seller's lines automatically (today staff do it by hand). |
| Stock count sheets | "Count in progress" that freezes the counted locations, blind counts, variance review, then apply. |
| Seller app multi-variant editor | Options and variant matrix in the Flutter seller app (the API already supports it). |
| Seller notifications | New order, approval decisions and payouts by push (from Phase 11) and email. |
| POS improvements | Shift open/close with cash-drawer count and variance report, cash in/out entries, refund at the till, thermal-printer friendly receipt (ESC/POS or print CSS). Offline mode is a stretch goal (queue sales, sync when online, conflict rules for stock). |
| Recently viewed | Storefront and app "recently viewed" list (local for guests, account-wide when signed in). |
| App section coverage | Render the remaining page-builder section types natively in the customer app. |

Tests:
- state machines for exchanges and partial payments;
- refunds add up to what was paid;
- frozen-stock behaviour during counts;
- POS shift totals;
- Flutter widget tests for the new seller screens.

---

## Phase 13 — Integrations

**Done and deployed 2026-12-18**: see [phase-13-report.md](phase-13-report.md) and [phase-13-plan.md](phase-13-plan.md). Every provider driver is built to the published API and **not yet verified with live keys**. Owner chose Shiprocket and Delhivery, WhatsApp Cloud API, and per-store keys entered in the admin or seller app.

| Item | Scope | Needs |
| --- | --- | --- |
| Razorpay go-live | Live keys per store, webhook setup guide, reconciliation report (settlements vs orders), live-mode checklist. | Razorpay account and KYC |
| Courier integration | Courier provider abstraction already exists ("manual"); add Shiprocket and/or Delhivery drivers: serviceability and rates at checkout, AWB booking, pickup scheduling, label from the courier, tracking webhooks updating shipments, NDR / RTO handling. | Courier account(s) |
| Automatic seller payouts | RazorpayX payouts from the marketplace ledger, with approval step, status webhooks and retries; manual recording stays as fallback. | RazorpayX account |
| Outgoing webhooks | Per-store endpoints for events (order created/paid/shipped, product updated, stock low); HMAC-signed, retried with back-off, delivery log. | none |
| Public API | Per-store API keys with scopes (read catalog, manage orders, ...), rate limits, OpenAPI docs, key rotation. | none |
| SMS / WhatsApp provider | Transactional messages (OTP-free order updates, delivery alerts) through a provider abstraction; opt-in and opt-out handled per customer. | Provider account (e.g. MSG91, Gupshup, WhatsApp Business API) |

Tests:
- provider clients mocked with recorded responses;
- webhook signature and retry behaviour;
- API key scope enforcement and tenant isolation;
- courier status mapping.

---

## Phase 14 — Marketing growth

**In progress** (started 2026-12-18): see [phase-14-plan.md](phase-14-plan.md).

The brief calls these "future marketing modules". Each is an optional module, off by default.

| Item | Scope |
| --- | --- |
| Loyalty points | Earn rules (per rupee, per order, first order), redeem at checkout as a discount (server-side, like coupons), expiry, points ledger, customer balance in account and app. |
| Referral system | Referral codes and links, rewards for referrer and friend (coupon or points) after the friend's first delivered order, fraud limits. |
| Gift cards | Sell digital gift cards (fixed or custom amount), email delivery with code, redeem as a payment method at checkout, balance check, ledger. |
| Email marketing | Customer segments (from orders and analytics), campaign editor reusing builder sections, send scheduling, unsubscribe (already in place for reminders), open and click tracking. |
| SMS / WhatsApp campaigns | Same segments and opt-in rules, through the Phase 13 provider. |
| Product comparison | Compare up to 4 products by attributes on the storefront and app. |

Tests:
- ledgers balance under concurrency (points, gift card balances);
- referral rewards only after delivery;
- campaigns respect opt-outs;
- consent recorded.

---

## Phase 15 — Internationalisation and catalog extensions

| Item | Scope |
| --- | --- |
| Multi-language | Translations for storefront UI and for store content (products, categories, pages, builder sections) per locale; language switcher; hreflang SEO; app localisation. |
| Multi-currency | Display currency with exchange rates (manual or provider), checkout currency rules (settle in INR or real multi-currency through the gateway), rounding rules, reports in base currency. |
| Blog / CMS | Posts, categories and tags, authors, SEO, RSS; reuse the page builder for post bodies. |
| B2B wholesale and quotes | Customer groups with price lists and tiered pricing, minimum order quantities, request-for-quote flow (staff reply with a quote that converts to an order), credit terms. |
| Pre-orders | Sell before stock arrives: expected date, separate reservation pool, partial payment option (Phase 12). |
| Rental products | Date-range booking, availability calendar, deposits, return inspection. |
| Multi-store inside one account | Several storefronts under one tenant sharing staff and optionally catalog and stock (noted in ADR 0002 as the answer to "one merchant, two logins"). Needs its own ADR first: it touches tenancy, domains and RLS. |

Each is a feature-flagged module. Multi-store and multi-currency each need an architecture
decision record before building.

---

## Phase 16 — Production launch

Goal: run the platform for real stores. **Every deployment step needs the owner's explicit
approval.**

| Item | Scope |
| --- | --- |
| Hosting and environments | Choose a provider; staging and production environments; managed PostgreSQL 17 with point-in-time recovery, managed Redis, S3-compatible storage; secrets in a secret manager. |
| Edge and domains | Adapt `infra/nginx/prod.conf`; wildcard TLS for `*.<root-domain>` plus automatic certificates for verified custom domains; CDN for media with image resizing (Phase 4 gap). |
| Database pooling | PgBouncer in transaction mode (connections are per request since Phase 10). |
| Staging measurements | Run `scripts/loadtest.py` against staging with the production images; set response-time targets; decide on response caching for catalog reads (Phase 10 gap). |
| Key rotation tool | Re-encryption command (`MultiFernet`) for `PAYMENT_ENCRYPTION_KEY` and `MFA_ENCRYPTION_KEY` (Phase 10 gap). |
| Monitoring and alerts | Sentry (already optional), uptime checks on `/healthz` and `/readyz`, alerts for error rate, latency, queue backlog and disk; log retention. |
| Backups drill | Run the monthly restore test from `docs/operations.md` once before launch. |
| Mobile releases | Release builds with signing keys, app icons and store listings per tenant (or a white-label process); Play Store first, App Store later. |
| Security review | Dependency audit, headers and TLS check, OWASP review of auth and payments, penetration test if budget allows. |
| Launch checklist | Legal pages (terms, privacy, refund policy) per store, GST invoice format sign-off (Phase 11), payment live-mode test with a real low-value order, rollback rehearsal. |

---

## Smaller items (fit into any phase)

- mypy in the CI gate: fix the existing typing errors, then make it blocking.
- Playwright in CI is non-blocking by owner decision; consider making it blocking once it has
  stayed green for a few weeks.
- Builder product sections: visual product picker instead of comma-separated addresses.
- Small-screen header layout polish on the storefront.
- `in_stock` filter: move availability computation into SQL if catalogs grow large.
- AI assistant: image alt text and translations (with Phase 15).
- Seller app: show coupon effects on seller orders.
