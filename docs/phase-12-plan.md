# Phase 12 plan: order and operations completeness

Status: **done, not deployed** (2026-12-17; see [phase-12-report.md](phase-12-report.md)). Started 2026-12-16. The owner asked for this phase to start. The choices
below were made autonomously, following the standing instruction. Source:
[roadmap-next.md](roadmap-next.md) § Phase 12.

## Principles

- **The server decides money.** Every amount (order totals, deposits, balances, exchange
  differences, refunds, till totals) is computed on the server inside a transaction and stored.
  The admin, the apps and documents show the stored amounts.
- **Refunds never exceed what was paid.**
  - Each refund is capped by its payment's remaining refundable amount (as today).
  - New: an order-level check that the refunds of all its payments add up to no more than what
    was paid.
- **Reuse, don't fork.**
  - Manual orders, exchange replacements and deposit balances go through the existing pricing,
    tax, stock-reservation and payment services.
  - Online payment always uses the existing Razorpay checkout and webhook; there is no new
    gateway.
- **Off until the store turns it on.**
  - Deposits (partial payments) and count freezes are opt-in per store or per product.
  - POS changes stay inside the optional POS module.
  - A store that changes nothing sees today's behaviour.
- **Tenant isolation everywhere.** Every new model is a `TenantOwnedModel` under RLS, and the tests
  check isolation between stores.
- **No deployment.** Nothing reaches eco.atro.in without the owner's approval.

## Order of work

Each step is committed separately, with its tests passing.

1. Multi-seller partial refunds (small, self-contained, fixes a manual chore)
2. Manual orders (staff-created)
3. Partial payments (deposit plus balance)
4. Exchanges
5. Stock count sheets
6. POS: shifts, cash drawer, cash in/out, refund at the till, printable receipt
7. Seller notifications (push and email)
8. Seller app: multi-variant editor
9. Recently viewed (storefront and customer app)
10. Customer app: section coverage

## 1. Multi-seller partial refunds

Today, when one seller rejects their part of an order that has other sellers, an internal note
tells staff to refund by hand.

**New:** `reject` refunds that seller's lines automatically, in the same transaction.
- The amount is the seller's net line amounts (after discounts) plus their tax, taken from the
  stored lines.
- Shipping is not refunded: it is still charged for the other sellers' items.
- Their reserved or committed stock goes back.
- The lines are marked cancelled: a new `OrderLine.cancelled_quantity`, so invoices, returns and
  payouts exclude them.

**By payment state:**
- **Paid online:** refunded to the original payment through the existing `_refund`.
- **COD not collected yet:** nothing is charged. The amount to collect is reduced
  (`Order.total` stays as placed; a new `Order.cancelled_total` and an `amount_due` property).
- **COD collected:** a manual refund entry, as today.

The customer sees one status event ("Items from X were cancelled and refunded: ₹…").

**Tests:**
- refund equals the seller's lines plus tax;
- the sum of refunds is never more than paid;
- COD orders collect less;
- payouts exclude the cancelled lines;
- isolation between stores.

## 2. Manual orders

**Admin → Orders → New order.** Staff search a customer (or enter name, email and phone for a new
one), add products and variants with quantities, choose the delivery address, see live pricing,
then choose a payment:

| Payment | What happens |
|---|---|
| Cash on delivery | Same as checkout COD: confirmed, stock committed. |
| Payment link | The order is created as `pending_payment` with stock reserved; the customer is emailed a secret link to the existing guest/customer order page, which runs the existing Razorpay checkout. The hold uses a longer expiry (a store setting, default 48 h). Unpaid orders are cancelled by the existing task. |
| Paid offline | Bank transfer, UPI to the shop's account, or cash at the counter. Staff record the method and a reference. The order is confirmed and paid, with a `Payment` of a new method `offline`. |

**Rules:**
- Pricing comes from a cart built server-side (`Cart` with a new `staff_owned` flag, never shown
  to the shopper). Coupons are allowed, and GST and shipping are the same as checkout.
- New `Order.channel = "manual"` and `created_by_id`. A new RBAC permission
  `orders.order.create`. The owner role has it; other roles get it in Access → Roles.
- Audit-logged. The customer gets the normal confirmation email.

## 3. Partial payments (deposit plus balance)

**Per product:** a `deposit_percent` (0 = off, the default), for made-to-order or custom items.
At checkout, if any line has a deposit, the shopper sees "Pay ₹X now, ₹Y later".
- **Paid online:** Razorpay charges the deposit. Lines without a deposit are due in full now.
- **COD:** not allowed together with a deposit (there would be nothing to secure).

**Order payment schedule:** a new `OrderInstallment` model (kind `deposit` or `balance`, amount,
due, status `due`, `paid` or `cancelled`, payment link). Order payment status gains
`partially_paid`.

**Balance:**
- **When it is due:** a store setting, `balance_due` = `before_dispatch` (default) or
  `on_delivery`.
  - **Before dispatch:** creating a shipment is blocked until the balance is paid.
  - **On delivery:** the balance is collected like COD and recorded when the order is marked
    delivered.
- **How it is paid:**
  - online by the customer from the order page (the existing Razorpay checkout, for the balance
    amount); or
  - recorded by staff as paid offline;
  - staff can also send the customer a reminder email with the link.

**State machine** (`unpaid → partially_paid → paid`, plus refunds):
- a cancellation refunds whatever was paid;
- refunds go across payments, newest first;
- tests cover every transition.

## 4. Exchanges

A return request gets a **resolution**: `refund` (today) or `exchange`.

**For an exchange:**
- Staff (or the customer, when requesting) pick replacement variants.
- On approval, the replacement is **reserved first**. If stock is short, approval fails with a
  clear message and nothing changes.
- A replacement order is created and linked: `Order.exchange_for`, `ReturnRequest.replacement_order`.
  It is priced at current prices. The value of the returned lines (net of discounts, plus tax,
  from the stored lines) is applied as an `exchange_credit`.

**Price difference:**
- **Replacement costs more:** the replacement waits for payment of the difference (`pending_payment`,
  the existing online checkout, or recorded offline). It is not dispatched until paid.
- **Replacement costs less:** the difference is refunded to the original payment when the returned
  items are received.
- **Equal:** confirmed at once.

The replacement ships through the normal fulfilment flow. If the return is rejected, or the
customer does not send the items back, the reserved replacement is released.

**Tests:**
- the state machine;
- refund equals credit minus replacement value;
- stock is never double-counted;
- isolation between stores.

## 5. Stock count sheets

Today a count is recorded in one step. **New:** a count *sheet* with statuses
`draft → in_progress → review → applied` (or `cancelled`).

**Starting a sheet:**
- It is for a location, and optionally a category or a list of items.
- Option **freeze**: while the sheet is in progress, stock at that location for those items cannot
  be adjusted, transferred out or received. Online sales and POS still reserve and sell, because
  stopping sales is worse. Their movements are recorded and taken into account at review, so the
  variance is "counted vs expected at the moment of counting".
- Option **blind count**: the counter does not see the expected quantities.

**Counting:** quantities are entered (scanner-friendly) in the admin or seller-staff screen.
Several saves are fine.

**Review:** a variance table (item, expected, counted, difference, value). Staff can set a line
to recount.

**Apply:** one `count` movement per line with a difference, as today.

**Tests:**
- frozen locations refuse adjustments, transfers and receipts with a clear error;
- sales during a count are accounted for;
- blind counts hide expected quantities in the API;
- applying is idempotent.

## 6. POS improvements (POS module only)

**Shifts:**
- Open with a starting float, per location and per staff member (one open shift per register,
  where a register is the location plus a name).
- Close with a counted cash amount. A variance report shows: expected cash (float + cash sales −
  cash refunds + cash in − cash out) against counted, and totals by tender.

**Cash in/out entries** have a reason, for example bank deposit or petty cash.

**Sales require an open shift** when the store turns on "Require a shift" (default on for new POS
set-ups; off for stores that already use POS, so nothing changes for them).

**Refund at the till:**
- Find a POS order by number or receipt and choose lines and quantities. Restocking is optional.
- The refund uses the original tender (cash comes from the drawer and is recorded on the current
  shift). It goes through the existing return/refund services.

**Receipt:** a printable receipt page with print CSS for 58 mm and 80 mm thermal paper. It holds the
store name, GSTIN, lines, tax, tender and change, plus a QR code linking to the order. ESC/POS
raw printing is out of scope (it needs a native bridge). Offline mode stays a stretch goal: not
in this phase.

**Tests:**
- shift totals add up;
- variance;
- one open shift per register;
- a refund on the shift reduces expected cash;
- the module being off hides everything.

## 7. Seller notifications

New pushes and emails to sellers:
- seller account approved or rejected;
- product approved or rejected;
- new order (push exists; email added);
- order cancelled by the store or the customer;
- payout recorded (push exists; email added).

**Rules:**
- Emails use the store's mail settings (`send_store_mail`).
- Each seller has preferences (email and push per category), stored on the existing notification
  preferences, so everything is on by default and can be turned off.

**Tests:** each trigger sends once (idempotent keys), preferences are respected, and isolation.

**As built:**
- The approval email is the existing invitation to set a password (the seller has no app or
  device before that), so no second email is sent.
- Account rejected, suspended or reinstated are always emailed (not switchable) and not pushed:
  a rejected applicant has no account, and a suspended seller is signed out.
- New preference keys: `products` (push), `email_seller_orders`, `email_payouts`,
  `email_products`. The seller app lists all six switches.
- Cancellation notices go only to sellers who were asked to act (not those still waiting for
  payment, already rejected or delivered).
- Code: `apps/notifications/sellers.py` and the `send_seller_email` task.

## 8. Seller app: multi-variant editor

In the Flutter seller app's product editor:
- options (for example Size, Colour; up to 3 with up to 20 values);
- a generated variant matrix with SKU, price, compare-at price, stock and an active flag per
  variant.

This uses the existing product API, which already supports options and variants. Validation errors
are shown per field. There are widget tests for adding an option, generating variants and editing a
row.

**As built:**
- Options are not free text: they are the store's own dropdown attributes marked "variant"
  (Size, Colour…), linked to the product's category, exactly as in the admin. The seller picks a
  category, then up to 3 of its options and the values to sell.
- Two small seller endpoints were needed:
  - `GET /seller/category-attributes?category=` returns the category's variant attributes, plus
    the required product attributes, so the app can ask for those too (text, number, dropdown,
    yes/no; other types show a note to ask the store);
  - `POST /seller/products/variant-matrix` uses the same rules and SKUs as the admin's.
- Regenerating after adding a value keeps existing rows (id, SKU, price, stock); only new
  combinations are added.
- Each row has SKU, price, compare-at price, stock (opening stock or a change) and an on-sale
  switch. Fields the app does not edit (barcode, weight, variant photos) are sent back unchanged.
- A product saved with variants stays a product with variants.

## 9. Recently viewed

**Storefront:**
- The product page records views in `localStorage` (last 20, product ids only).
- A "Recently viewed" strip on product pages and the cart is filled from the existing public
  product API (only live products from this store).
- When signed in, views are also stored server-side: a new `RecentlyViewed` model, per customer,
  capped at 50, under RLS. On sign-in the guest list is merged.
- Customers can clear it from their account.

**Customer app:** the same, using local storage for guests and the API when signed in.

**As built:**
- API: `GET/POST/DELETE /account/recently-viewed`. A POST takes up to 20 product ids, newest
  first. Unknown, hidden or other stores' ids are skipped, and repeats move to the top. The list
  shows only live products. It is erased with the account.
- Guests' cards come from the public product API (`?ids=`), shown in viewing order.
- After sign-in, the device list is sent once to the account and then emptied, so another device
  signed in to the same account sees the same list.
- Storefront: a strip on product pages (without the product being viewed) and on the cart (empty
  or not), plus an account page "Recently viewed" with "Clear history".
- Customer app: the device list is kept in secure storage (the existing dependency; no new
  package). The app has the same strips on the product and cart screens, and a "Recently viewed"
  screen in the account with "Clear".

## 10. Customer app: section coverage

Render these natively:
- `image_slider`;
- `best_sellers`;
- `video` (a thumbnail that opens the link);
- `testimonials`;
- `brand_logos`;
- `newsletter` (the existing subscribe endpoint);
- `columns`;
- `bento_grid`.

`header`, `navigation` and `footer` stay skipped: the app has its own navigation. Widget tests
check each type renders from sample data and that unknown types are skipped.

**As built:**
- **Best sellers were empty everywhere, the web included.** The web renderer never fetched them
  ("needs order history"). The public product API now has `sort=best_selling`: units sold in the
  last 90 days, from orders confirmed or further along and not cancelled, returned or refunded,
  net of cancelled items. Products with no sales are left out. The web storefront and the app both
  use it, for `best_sellers` and for carousels with the best-sellers source.
- Links in sections: store paths the app has (products, categories, cart, search, wishlist,
  orders, account) open app screens. Other store pages and https links open in the browser
  through `url_launcher`, a new dependency of the customer app, with a matching Android
  `<queries>` entry. Any other link is ignored.
- Video: a 16:9 tile with a play icon that opens the video. YouTube shows its own preview image;
  Vimeo and mp4 show a plain dark tile. Links are parsed by the same rules as the web.
- Image slider: a swipeable slider with dots; autoplay follows the section setting and interval.
- Newsletter: posts to the existing `/newsletter` endpoint and shows the same thanks message as
  the web.
- Columns: phones get fewer, wider columns than the section asks for (at least 160 px each).
- Bento grid: two columns; wide and large tiles span both, tall and large tiles are taller. The
  tile colours are used only when they are valid hex colours.

## Out of scope (listed as gaps in the report)

- Offline POS (queued sales and sync).
- ESC/POS raw printing; receipts use print CSS.
- Razorpay Payment Links API. Manual orders use the store's own order page with the existing
  checkout instead, which needs no new Razorpay product.

## Tests

- **Backend:**
  - state machines for exchanges and partial payments;
  - refunds add up to what was paid;
  - frozen-stock behaviour during counts;
  - POS shift totals;
  - manual order payments;
  - seller notification triggers;
  - recently viewed;
  - RBAC and isolation for each new endpoint.
- **Web:** unit tests for the new admin models (variance and shift maths shown in the UI).
- **Flutter:** widget tests for the seller variant editor and the new customer sections.
- **Playwright:** manual order with payment link paid online; deposit checkout and balance payment;
  exchange end to end; count sheet with freeze; POS shift open, sell, refund, close. Full suite
  twice.
