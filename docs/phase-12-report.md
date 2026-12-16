# Phase 12 report: order and operations completeness

Status date: 2026-12-17. Scope as planned in [phase-12-plan.md](phase-12-plan.md). The plan's
"As built" notes give the detail of each step.

**Deployed** to eco.atro.in on 2026-12-17 with the owner's approval (code 5d245ed; rollback point
8ba6698; a database backup was taken just before). All 14 migrations applied, and every other site
on the shared server answered as before. New app builds have not been released yet.

## Verification

| Area | Result |
| --- | --- |
| Backend | **461 tests pass** on PostgreSQL 17 under RLS. 37 are new in this phase: seller refunds 4, manual orders 8, deposits 6, exchanges 5, count sheets 3, POS shifts 4, seller notifications 3, seller variants 1, recently viewed 2, best sellers 1. ruff (lint and format) is clean, no migrations are missing, and the OpenAPI export and generated client are in sync. `check --deploy` with production settings reports no issues. |
| Web | Typecheck, ESLint and unit tests are clean across the workspace (64 tests). Updated: the catalog model test and the best-sellers query in the section queries test. |
| End-to-end | The full Playwright suite passed **twice in a row, 82/82** both times (10.0 min and 11.3 min). New: `phase12.spec.ts` (5 tests: phone order paid from the emailed link, deposit then balance, exchange, frozen count sheet, recently viewed). The POS test in `growth.spec.ts` now opens a shift, prints the receipt page, refunds at the till and closes with a variance. |
| Android build | `flutter build apk --debug` for the customer app succeeds with the new `url_launcher` plugin. |
| Mobile | `dart format` (CI width) and `flutter analyze` are clean. **78 unit and widget tests** pass (shared package 31, customer app 34, seller app 13). New: seller variant editor 3, recently viewed 4, section rendering 10, section and video parsing 2. |
| CI | All six jobs (backend, web, e2e, mobile, docker, API contract) are green on the final commit of every step. Two runs were not green: 90e4afb's run was cancelled when the format fix 49d2c80 was pushed, and a0a97d9 failed the web typecheck in the new e2e test, which 015c5e9 fixed (see "Bugs"). |

## Delivered

Commits on `main`, one per step: 740c176, 49937f2, 953c5c1, 35c3a8a, 90e4afb (+49d2c80),
2d4cb63, fd09794, 004e8d0, a0a97d9 (+015c5e9), b3818d0, and the report commit.

**1. Seller rejections refund automatically** (740c176).
- When one seller rejects their part of a multi-seller order, their lines are cancelled
  (`OrderLine.cancelled_quantity`), their stock goes back and their share is refunded in the same
  transaction. The share is the net line amounts plus tax; shipping is not refunded.
- Paid online: refunded to the payment. COD not collected yet: the amount to collect goes down
  (`Order.cancelled_total`). COD collected: a manual refund entry, as before.
- Payouts and invoices exclude the cancelled lines.

**2. Manual orders** (49937f2).
- Admin → Orders → New order. Staff choose the customer (or enter a new one), the products and
  the address, and see live totals with coupons, GST and shipping.
- Three ways to pay:
  - **cash on delivery**;
  - **payment link:** the customer gets an email with a private link to the normal order page
    and pays through the existing Razorpay checkout. Stock is held for a store-set time
    (default 48 h);
  - **paid offline:** bank transfer, UPI or cash, with a reference.
- `Order.channel = manual`, created by, audit log. New permission `orders.order.create` (owner
  role by default).

**3. Partial payments** (953c5c1).
- Per product `deposit_percent` (off by default). The checkout shows "Pay ₹X now, ₹Y later"; COD
  is not offered with a deposit.
- A payment schedule on the order (`OrderInstallment`: deposit and balance) and a
  `partially_paid` status.
- The store decides when the balance is due:
  - **before dispatch** (default): creating a shipment is refused until it is paid;
  - **on delivery**: it is collected like COD.
- The customer pays the balance from the order page, or staff record it as paid offline. Staff
  can send a reminder email.
- A cancellation refunds what was paid, across payments, newest first.

**4. Exchanges** (35c3a8a).
- A return request can ask for an exchange instead of a refund, if the store allows exchanges
  (off by default). The customer or staff choose the replacement variants of the same product.
- On approval the replacement order is created first, with its stock reserved, and confirmed.
  The returned items' value is applied to it as exchange credit.
  - **Replacement costs more:** the difference is due, and the order is not dispatched until it
    is paid.
  - **Replacement costs less:** the difference is refunded when the returned items arrive.
- If the replacement is cancelled, the return goes back to cancelled and the credit to the
  original payment. Customers cannot cancel replacement orders themselves.

**5. Stock count sheets** (90e4afb).
- Admin → Inventory → Count sheets: draft → in progress → review → applied (or cancelled). A
  sheet covers a location, optionally one category.
- **Freeze:** while counting, adjustments, transfers, write-offs and purchase receipts for those
  items at that location are refused. Sales go on, and the variance is measured against stock at
  the moment of counting.
- **Blind count:** expected quantities are hidden from the counter.
- Scan-friendly entry, a variance review with values, recount flags, and an idempotent "Apply".
- The old single-step count is kept as "Quick counts".

**6. POS** (2d4cb63).
- **Shifts** per register: an opening float, and a close with counted cash and a variance
  report. Expected cash is float + cash sales − cash refunds + cash in − cash out; totals are
  also shown by tender.
- **Cash in and out entries** with a reason (bank deposit, petty cash, float top-up, other).
- **Sales need an open shift.** This is on for new POS stores and off for stores that already
  sold through POS, so nothing changes for them.
- **Refund at the till:** find a sale by order or receipt number, choose lines and quantities.
  It goes through the existing return and refund services, and cash refunds count on the shift.
- **Printable receipt** for 58 and 80 mm paper, with GSTIN, tax, tender and change, and a QR
  code that links to the order.
- New permissions: `pos.shift.create`, `pos.refund.create`, `pos.settings.manage_settings`.

**7. Seller notifications** (fd09794).
- Push and email to sellers for:
  - a new order to accept;
  - an order cancelled by the store or the customer;
  - a payout recorded;
  - a product approved or rejected.
- Rejection, suspension and reinstatement of the seller account are always emailed; there is no
  push for these.
- Each event goes out at most once per channel.
- Sellers switch each push and each email off separately in the seller app (six switches, all
  on by default).

**8. Seller app: products with variants** (004e8d0).
- In the seller app, a seller:
  - picks a category;
  - picks up to 3 of the store's options for that category (Size, Colour…) and their values;
  - generates one row per combination.
- Each row has a SKU, price, compare-at price, stock and an on-sale switch.
- Regenerating keeps the existing rows. Required category details are asked for, and errors
  show on the right field and row.
- New seller endpoints: `category-attributes` and `products/variant-matrix`. They use the same
  rules as the admin.

**9. Recently viewed** (a0a97d9).
- A strip on product pages and the cart, and a list with "Clear" in the account, on the
  storefront and in the customer app.
- **Guests:** the list is kept on the device, up to 20 products.
- **After sign-in:** it moves to the account. The account keeps the last 50 (`RecentlyViewed`,
  RLS), so every device signed in to it sees the same list. The list is erased with the account.

**10. Customer app sections and best sellers** (b3818d0).
- The app now renders these sections itself:
  - image slider (swipe, dots, autoplay);
  - best sellers;
  - video (a play tile that opens the video);
  - testimonials;
  - brand logos;
  - newsletter;
  - columns;
  - bento grid.
- Header, navigation, footer and unknown types are still skipped.
- **Links in sections:** store paths the app has open app screens. Other store pages and https
  links open in the browser.
- **Best sellers were empty everywhere, including the web**, which never fetched them. The
  product API gained `sort=best_selling`: units sold in the last 90 days, in orders that went
  ahead. Products with no sales are left out. The storefront and the app both use it.

## Bugs found and fixed during this phase

- An exchange test used a return reason that does not exist (`wrong_size`; the valid one is
  `size_fit`).
- **POS shifts:**
  - The "require a shift" setting was created lazily *after* the first sale, so it switched
    itself off for new stores. It is now read before the sale.
  - The schema had two components named "Receipt". The POS one is now `PosReceipt`.
- **Count sheets:**
  - The list query had no order, which drf-spectacular warned about.
  - A non-UTF-8 "×" was written into a source file.
  - A commit went in without `ruff format` and failed CI; it was fixed in 49d2c80.
- **Seller app editor:** opening a saved product with variants crashed before its category's
  options had loaded. Found by the new widget test and fixed.
- **Recently viewed:** the e2e test failed the web typecheck in CI (array index typing). It was
  fixed in 015c5e9. My local check had only read the end of the output; exit codes are now
  checked.
- **Best sellers:** the web storefront's best-sellers section never showed products. See step 10.

## Decisions

- **Seller account status messages are always emailed.** Approval is already announced by the
  invitation to set a password, so no second email is sent.
- **Count variance is measured at the moment of counting.** Sales during the count are taken
  into account rather than blocked.
- **Exchange credit comes from the original payment.** The returned value is set aside from the
  original order's refundable amount and applied to the replacement. Any unused part is
  refunded when the items arrive, never before.
- **Seller options are the store's own attributes.** Sellers do not type free-text options. This
  keeps storefront filters and the admin consistent.
- **Best sellers count the last 90 days** of orders that went ahead, net of cancelled items. They
  are not cached: the query is one grouped subquery on indexed columns.
- **Manual-order payment links use the store's own order page and Razorpay checkout**, not the
  Razorpay Payment Links API, which would need a separate Razorpay product.

## Deployment notes

- Migrations to apply:
  - `orders` 0008–0013;
  - `payments` 0004–0006;
  - `catalog` 0008;
  - `inventory` 0004;
  - `pos` 0001;
  - `notifications` 0005;
  - `customers` 0003.
- All migrations only add tables or columns. Each new tenant table has RLS and same-tenant
  triggers.
- `sync_permissions` runs after migrate, adding `orders.order.create` and the three POS
  permissions. Only the owner role gets them automatically; other roles need them assigned in
  Access → Roles.
- The new customer app (url_launcher, sections, recently viewed) and seller app (variant editor,
  notification switches) need new app builds. The APIs stay compatible with the apps already
  installed.
- Stores that already sell through POS keep selling without shifts until they turn shifts on.

## Known gaps (not marked as done)

- **Offline POS** (queued sales and sync) is not built. It was a stretch goal.
- **ESC/POS raw printing** is not built. Receipts use print CSS for thermal paper.
- **Razorpay Payment Links API** is not used. See Decisions.
- **Exchanges in the customer app:** the app shows returns but cannot ask for an exchange yet.
  The storefront can.
- **Guest exchange emails** carry a new private link for the replacement order.
- **Count sheets for seller staff:** only the admin has the count sheet screens. Sellers keep
  using stock adjustments.
- **New permissions need assigning:** roles other than the owner need the new permissions
  (`orders.order.create`, `pos.shift.create`, `pos.refund.create`,
  `pos.settings.manage_settings`) in Access → Roles.
- **No admin unit tests for shift or variance maths.** The plan listed them, but the amounts
  come from the server (the "server decides money" principle), so the admin has no maths to
  test. The screens are covered by the e2e tests instead.
- **Section links in the app:** in-app section links to store pages the app does not have
  (e.g. `/pages/about`) open in the browser.
