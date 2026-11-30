# Phase 9 plan — Seller marketplace and logistics

Status: complete (2026-11-30), see [phase-9-report.md](phase-9-report.md). Decided autonomously per owner instruction.

Sources:
- Master prompt §11 "Optional Multi-Vendor System": *"Do not activate multi-vendor functionality
  automatically."*
- Master prompt §13 "Seller Flutter App": *"Only authorized sellers can access their own data."*
- The logistics items deferred from Phase 8: shipping labels and courier integration.

## Principles

- **Off by default.** Every marketplace endpoint, screen and storefront element is gated on the
  store's `multivendor` module, which only the store owner (or the plan) can enable. Single-seller
  stores see no change.
- **Sellers belong to one store.**
  - They use the existing `seller` realm (`/api/v1/seller`, separate tokens).
  - Every seller query is scoped to the signed-in seller's own records. Another seller's product,
    order or payout returns 404.
  - Row-level security still isolates stores from each other.
- **Money is a ledger.** Each delivered seller order line creates an earning entry: gross minus
  commission, held until the return window closes, then available. Refunds and returns create
  reversal entries. Payouts draw down the available balance, and balances are always computed from
  the ledger.

## Scope

| Area | Scope |
| --- | --- |
| Module and settings | Store setting: marketplace mode on or off (needs the `multivendor` module); whether new sellers and new seller products need approval; default commission. |
| Seller onboarding | Public application form: business name, contact, GSTIN / PAN (validated format), pickup address, bank details. Bank account details are encrypted at rest and shown masked. The seller account is created on approval, with an email invitation to set a password. Statuses: pending, approved, rejected, suspended. |
| Seller profiles | Public seller page (`/s/<slug>`): name, description, logo, rating, products. "Sold by" shown on product pages. |
| Seller products | Sellers create and edit their own products: catalog engine, variants, images. Seller products go through product approval (pending → approved / rejected with a reason) before they can be active. Staff keep full control. |
| Seller inventory | Each seller gets their own location (`Location.type = seller`, the field reserved in Phase 6). Sellers adjust only their own stock; reservations and checkout keep working unchanged. |
| Seller orders | An order containing a seller's products creates one seller sub-order per seller (split by seller). The seller accepts or rejects it, then marks it packed and dispatched (courier and tracking), feeding the main order's shipments and timeline. |
| Commission | Rules: fixed, percentage, product-based, category-based, seller-based. The most specific matching rule wins (product → seller → category → store default), and the rule used is recorded on each line. |
| Earnings and payouts | Ledger as above. Staff create payouts (manual bank transfer recorded with a reference: UTR); the payout gateway API is listed as a gap. Sellers see balance, entries and payout history. |
| Seller analytics | Sales, orders, units, earnings by day; top products. |
| Seller reviews | Customers rate the seller on delivered sub-orders. Average shown on the seller page. |
| Logistics | Shipping zones by PIN-code prefix / state, with rates (flat per zone, free above a threshold) replacing the single flat fee when configured. Shipping label PDF (sender, receiver, order, weight, barcode) for shipments. A courier abstraction (`manual` now; a Shiprocket / Delhivery driver needs credentials) with tracking links. |
| Store admin UI | Marketplace tab: applications, sellers, product approvals, commission rules, payouts, settings. Shipping zones. |
| Seller web portal | Not planned: the seller app is the Flutter app (§13). |
| Flutter seller app | Sign in, dashboard, products (create / edit, variants, image upload), inventory, orders (accept, pack, dispatch), sales report, earnings and commission details, payouts. Notifications are listed as a gap (in-app list only). |

## Tests

- **Isolation:** seller A can never read or change seller B's products, stock, orders or payouts,
  and can't act in another store. Staff tokens can't use seller endpoints, and vice versa.
- **Module gating:** with the module off, every marketplace endpoint returns 404 and the storefront
  is unchanged.
- **Commission:** rule precedence for each type, plus rounding.
- **Ledger:** hold → available after the window; return and refund reversals; payouts can't exceed
  the available balance.
- **Order split:** sub-orders, acceptance, dispatch feeding the main order, and cancellation of a
  sub-order.
- **Logistics:** zone matching and rates; label PDF.
- **Playwright:** apply → approve → seller product approval → customer buys → seller dispatches
  (via API) → delivery → earnings → payout.
- **Flutter:** widget tests for the seller app, plus an on-device run.
