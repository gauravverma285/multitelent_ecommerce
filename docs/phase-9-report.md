# Phase 9 report — Seller marketplace and logistics

Status date: 2026-11-30. Scope as planned in [phase-9-plan.md](phase-9-plan.md).

## Verification

| Area | Result |
| --- | --- |
| Backend | **315 tests pass** on PostgreSQL 17 under RLS (9 new for Phase 9), coverage 93%; ruff clean; no missing migrations; strict OpenAPI export (store, admin, platform and the new seller document) and generated web client in sync |
| Web | Typecheck, ESLint and unit tests (44) for admin, storefront and shared packages |
| End-to-end | **61/61 Playwright tests pass** on a clean run (53 earlier + 8 new in `marketplace.spec.ts`). In an earlier full run that overlapped the backend coverage run, one page-builder test timed out (and the 3 builder tests after it did not run); the builder spec then passed 6/6 alone and the whole suite passed on the clean rerun. |
| Mobile | `dart format` (CI width) and `flutter analyze` clean; seller app widget tests (10): validation, order accept → pack → dispatch, dashboard, products, earnings. **On the connected phone** the seller app signed in to a marketplace store and showed live dashboard, products (approval + stock) and earnings / payout data. |

## Off unless the store turns it on

*"Do not activate multi-vendor functionality automatically."*

- The marketplace is active only when **all three** hold:
  1. the store's plan includes the `multivendor` module;
  2. the owner enabled the module (Admin → Modules);
  3. the owner switched marketplace mode on (Admin → Marketplace).
- Migrations, plan changes and module enablement never switch it on. The switch can't be turned on
  while the module is off (409).
- While it is off:
  - every seller, marketplace-admin and marketplace-storefront endpoint answers 404;
  - seller products are hidden from the storefront and sellers cannot sign in to the seller API;
  - nothing is deleted. Turning it back on restores the previous state.
- Shipping zones and shipping labels are logistics features for every store, marketplace or not.

## Seller data isolation

*"Only authorized sellers can access their own data."*

- Sellers are users of the existing `seller` realm: separate tokens, audience and routes
  (`/api/v1/seller`). Staff and customer tokens are refused there, and seller tokens are refused on
  the admin and store APIs (tests).
- Every seller query is filtered by the signed-in seller. Another seller's product, stock row,
  order, label, earning or payout answers 404 (tests).
- Sellers can only attach images they uploaded themselves, and can only adjust stock at their own
  location.
- Database guarantees: row-level security on all eight marketplace tables, plus same-store triggers
  on every foreign key, including `catalog.Product.seller` and `orders.OrderLine.seller`.
- Until a seller accepts an order they see only the delivery city, state and PIN code. The full
  address appears after acceptance. The customer's email and account details are never shown.
- **Bank details** are encrypted with Fernet (`PAYMENT_ENCRYPTION_KEY`). The API only ever returns
  `•••• last4`.
- **Suspension** revokes all the seller's sessions immediately and hides their products and public
  page.

## Delivered

**Onboarding.**
- `/sell` on the storefront is the application form.
- Validation:
  - GSTIN (format, and must contain the PAN), PAN and IFSC;
  - account number of 9–18 digits;
  - Indian mobile number;
  - pickup address checked with the customer address rules.
- One application per email.
- Approval creates the seller account (with no usable password), a dedicated seller stock location
  (`Location.type = seller`) and an invitation email. The email links to
  `/seller/reset-password` on the storefront.
- Statuses: pending → approved / rejected; approved ⇄ suspended. Every change is audited.

**Seller products and stock.**
- Sellers create and edit simple or variable physical products through the same catalog engine as
  staff. Bundles and downloads are store-only.
- With "review seller products" on (the default), new and edited products wait in **Product
  approvals**. Rejection sends a reason back to the seller.
- Storefront visibility: approved product and approved seller, while the marketplace is on.
- Product pages show "Sold by" with a link to the seller page `/s/<slug>`. That page shows the name,
  city, "selling since", rating and products. The product list accepts a `seller` filter.
- Sellers adjust stock only at their own location. Reservations, checkout and restocking are the
  unchanged Phase 6/8 machinery.

**Orders.**
- Checkout assigns each seller line, computes its commission and opens one **seller order** per
  seller (`ORD-0001-V1`, …). It is "awaiting payment" until an online payment is verified.
- The seller accepts (or rejects with a reason), packs, then dispatches with a courier and tracking
  number. Dispatch creates a real shipment for that seller's lines only, so the main order moves to
  partially shipped / shipped. Known couriers get their tracking link.
- If a seller rejects an order made up only of their items, the order is cancelled: stock goes back
  and online payments are refunded. Otherwise the customer and staff are told in the timeline.
- Store staff see every seller order (Admin → Marketplace → Seller orders).

**Commission.**
- Rules can be percentage or fixed per unit, on a product, a seller or a category.
- Precedence: product → seller → category (deepest first) → store default.
- Rounding is half-up to the paisa and capped at the line total.
- The rule used is recorded on each order line, e.g. `seller (5.00%)`.

**Earnings ledger and payouts.**
- On delivery, the seller earns the sale minus commission. The entry is **held until the return
  window ends**, then becomes available.
- A received return creates a reversal for the returned units.
- Staff record payouts (bank transfer with a UTR reference). A payout can't exceed the available
  balance: the check runs under a row lock, so two payouts can't overspend.
- Balances (available, held, paid out, lifetime) are always computed from the ledger.

**Seller reviews.**
- After delivery the customer can rate each seller once (1–5 with a comment) from the order page.
- The average is shown on the seller page.

**Logistics.**
- **Shipping zones**: PIN-code prefixes and/or states, a rate, and optional free shipping above a
  threshold. The longest matching PIN prefix wins, then the state. Otherwise the flat fee from
  Phase 8 applies. The cart estimate uses the customer's default address; checkout uses the chosen
  address.
- **Shipping label PDF** (4×6 in): receiver, sender (seller pickup address or the store), order and
  shipment numbers, weight, COD amount or "prepaid", and a Code128 barcode. Staff get it from the
  order page; sellers get it for their own seller orders.

**Store admin UI.**
- Marketplace section: Settings (switch, default commission, approval on/off), Sellers
  (applications with KYC and masked bank details; approve, reject, suspend, reactivate; balances),
  Product approvals, Commission rules, Payouts, Seller orders.
- Orders → Shipping zones.
- New permissions (`marketplace.*`) are in the dynamic RBAC catalog. The Owner role receives them
  automatically.

**Flutter seller app.**
- Sign-in.
- Dashboard: last 30 days, new orders to accept, top products.
- Products: create and edit with photo upload from the gallery, opening stock or stock changes, and
  review status with the store's feedback.
- Orders: filters; accept, reject, pack, dispatch with courier and AWB.
- Earnings: balances, activity, payouts.
- It explains when the store has no marketplace or has it switched off.

## Known gaps (not marked as done)

- **Courier APIs.** Shiprocket and Delhivery booking, rates and live tracking need courier
  credentials. Couriers are "manual with a tracking link" for now.
- **Payout gateway.** Payouts are recorded bank transfers. Automatic RazorpayX payouts need an
  account.
- **Seller notifications.** No push or email notifications to sellers for new orders yet (the app
  dashboard shows them). The approval invitation email is sent.
- **Seller app scope.** It edits single-variant products. Multi-variant seller products work
  through the seller API but have no editor in the app yet. Seller logo and banner are not
  implemented.
- **Partial seller refunds.** When one seller rejects in a multi-seller order, staff refund those
  items manually (the timeline tells them).
- The phone run used a debug build on a dev store created by the e2e suite. No release build or
  store submission was made (deployment needs your approval).
