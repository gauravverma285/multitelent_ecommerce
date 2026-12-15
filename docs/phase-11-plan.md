# Phase 11 plan — Customer essentials

Status: **in progress** (started 2026-12-15). The owner asked for this phase to start. The choices
below were made autonomously, following the standing instruction. Source:
[roadmap-next.md](roadmap-next.md) § Phase 11.

## Principles

- **The server decides money.** Tax is computed only on the server, inside the checkout
  transaction, from the same net line amounts that coupons already produce. The amounts are then
  stored on the order. Invoices, refunds, analytics and CSV read these stored amounts and never
  recompute them.
- **Off until the store turns it on.**
  - GST, guest checkout and push notifications all start disabled.
  - A store that changes nothing sees exactly the behaviour it has today.
- **Nothing breaks without credentials.**
  - Without Firebase credentials, push is disabled and shows a clear message.
  - The Flutter apps still build and run without a Firebase project.
  - Without Razorpay keys, the simulator stays in use for development.
- **Tenant isolation everywhere.**
  - Device tokens, guest order links, import jobs and tax settings are all per store.
  - Tests check isolation between stores for each of them.
- **No deployment.** Nothing reaches eco.atro.in without the owner's approval.

## Order of work

1. GST tax engine and GST invoices (backend, then admin and storefront display)
2. Guest checkout (backend, then storefront)
3. Product CSV import / export (backend, then admin)
4. Customer app: personalisation and native Razorpay checkout
5. Push notifications (backend with a mocked FCM client, then both apps)

Each step is committed separately, with its tests passing.

## 1. GST tax engine and invoices

**Store tax settings.** A new `TaxSettings` model, one per store:
- `gst_enabled` (default off);
- GSTIN, validated by format, state code and checksum;
- legal name and registered address;
- state code. It is derived from the GSTIN and stored separately for clarity;
- shipping GST rate (default 18 %, editable);
- `prices_include_tax` (always on in this phase, because catalog prices are tax-inclusive);
- invoice prefix.

**Product data.**
- New fields `hsn_code` and `gst_rate` on `Category`, and `hsn_code` and `gst_rate` on `Product`.
- A product uses its own values first, then its primary category's values.
- Allowed rates: 0, 0.25, 3, 5, 12, 18, 28 and 40 %. The list includes both the pre-2025 and the
  post-2025 slabs, and the store picks the rates that apply.
- A product with no rate while GST is on is a **checkout-blocking configuration error for staff**.
  The admin shows it on the product and in a "products missing tax data" list. The shopper sees a
  generic "cannot be ordered right now" message, never the tax detail.

**Calculation.** For each line:
- `net` is the line total minus the line's discount share;
- `taxable = net / (1 + r)`, rounded half-up to paise;
- `tax = net - taxable`;
- intra-state supply: `cgst = round(tax / 2)` and `sgst = tax - cgst`, so the parts always add up
  to the line tax;
- inter-state supply: `igst = tax`.

Place of supply is the state of the shipping address. For orders with no shipping, it is the
billing address, and then the store's own state.

Shipping is taxed the same way at the shipping rate, after any shipping discount. Order totals are
the sums of the line values. The amount the customer pays does not change, because prices are
tax-inclusive.

**Snapshot on the order.**
- `OrderLine`: `hsn_code`, `gst_rate`, `taxable_value`, `cgst`, `sgst`, `igst`.
- `Order`:
  - `tax_total`, `shipping_taxable`, `shipping_tax`;
  - `place_of_supply`;
  - a seller GSTIN snapshot;
  - `invoice_number` and `invoice_date`.

**Invoice numbers.**
- GST needs a sequential series per financial year.
- A new `InvoiceSequence` counter (store, financial year) assigns the number under a row lock when
  the order is confirmed (paid online, or placed with COD / POS).
- Cancelled orders keep their number, and no number is ever reused.
- The format is `{prefix}/{FY}/{n:05d}`, for example `INV/2026-27/00042`.

**Invoice PDF.** When GST is on, the invoice is titled "Tax Invoice" and shows:
- the seller's legal name, address and GSTIN;
- the buyer's name and address, plus the buyer's GSTIN if one was given in an optional checkout
  field (B2B);
- the place of supply;
- per line: HSN, rate, taxable value and the tax columns;
- a tax summary by rate;
- the total in words.

When GST is off, the invoice keeps its current form.

**Refunds and returns.** A credit note is out of scope for this phase and will be listed as a gap.
Refund amounts stay as they are today.

**Analytics and CSV.** Sales reports add taxable value and tax columns. A new "GST summary"
report shows the period's tax by rate and by intra-state / inter-state, with CSV export.

**Accountant review.** The report will flag that an accountant must confirm the invoice format and
rounding before the stores go live with GST.

## 2. Guest checkout

- **Store setting.**
  - `CheckoutSettings.allow_guest_checkout`, default off.
  - `guest_cod_limit`: the largest COD total for guests. 0 means guests cannot use COD.
- **Checkout without signing in.**
  - The cart works from its token, as it already does.
  - Checkout requires email, phone and address, and the address is not saved to any account.
  - Coupons that have customer conditions (first order, specific customers, per-customer limits)
    are refused with "Sign in to use this code".
- **Abuse limits.**
  - Guest checkout is throttled per IP and per email.
  - Online payment works for guests as it does for customers.
- **Order access.**
  - A random 32-byte token is stored only as a SHA-256 hash.
  - The confirmation page and the order email carry the link `/order/<number>?key=<token>`.
  - Without a valid key the order returns 404.
  - The link shows status, lines, the invoice PDF and payment retry. It does not allow returns or
    reviews, which need an account.
- **Create an account afterwards.**
  - The confirmation page offers registration with the email prefilled.
  - After the email is verified, guest orders with that email (in the same store) are attached to
    the account.
- **Admin.** Orders show a "Guest" badge.

## 3. Product CSV import / export

**Export.**
- One row per variant: product fields, category path, attributes as `attr:<code>`, variant
  options, price, compare-at price, cost, barcode, weight, HSN, GST rate and status.
- Small catalogs stream directly. More than 2,000 rows run as a Celery job and produce a file to
  download.
- Permission `catalog.product.export`.

**Import.**
- Upload, then a **dry run** shows what would change: rows to create, update or skip, with errors
  per row and column.
- Then apply, which runs in the background.
- Matching is by SKU: an existing SKU updates its variant and product, and a new SKU creates them.
  Variants of one product are grouped by the `product_handle` column.
- Limits: 5 MB and 20,000 rows. The file must be UTF-8 (a BOM is tolerated).
- Every value goes through the same validation the product editor uses, including attribute
  types, category existence and price rules.
- Applying is all-or-nothing per product: a failing product is reported and the others still
  apply.
- `ImportJob` model: status, counts, error report as a downloadable CSV, created by, audit entry.
- Permission `catalog.product.import`.

## 4. Customer app: personalisation and in-app payment

- **Personalisation.**
  - The product page renders the product's customisation fields (text with a maximum length, and
    choice), with required-field checks.
  - The cart and the order show the entered values.
  - The server already validates them (`_clean_customization`).
- **In-app payment.**
  - Uses the `razorpay_flutter` package.
  - Checkout calls the existing `start_online_payment`, opens the native sheet, then posts the
    result to the existing `verify-payment` endpoint. The signature check stays on the server.
  - When the simulator is active (development), the app uses the existing simulate endpoint
    instead.
  - Cancelled or failed payments leave the order pending, with a "Pay now" retry.

## 5. Push notifications (FCM)

**Backend (`apps.notifications`).**
- `DeviceToken` model:
  - fields: store, user, app (`customer` / `seller`), platform, token, last seen;
  - the token is unique per store, app and token;
  - a token moves to the new user when someone else signs in on the same device.
- `NotificationPreference` model, per user: order updates, delivery, returns, and for sellers new
  orders and payouts. All default on.
- Sender:
  - The FCM HTTP v1 API, using a service account from `FCM_CREDENTIALS_FILE` (environment, one
    Firebase project for the platform apps).
  - Tokens that FCM reports as `UNREGISTERED` or `INVALID_ARGUMENT` are deleted.
  - Sending is idempotent per event.
- Triggers, as Celery tasks after commit:
  - customer: order confirmed, shipped, out for delivery or delivered, cancelled, return decided,
    refund issued;
  - seller: new order to accept, payout recorded.

**Apps.**
- Ask for notification permission after sign-in, then register and refresh the token.
- Unregister on sign-out.
- Tapping a notification opens the order.
- A notification settings screen.
- Firebase is initialised from `--dart-define` values. Without them, push is skipped and the apps
  work as they do today.

**Owner input needed at the end.**
- A Firebase project with Android apps for `com.commerceplatform.customer_app` and
  `com.commerceplatform.seller_app`.
- A service-account JSON for the server.
- iOS waits for an Apple developer account.

## Out of scope (listed as gaps in the report)

- GST credit notes for returns.
- E-invoicing (IRN / QR from the GST portal) and e-way bills.
- TCS for marketplace sellers.
- iOS push.
- Push marketing campaigns (Phase 14).

## Tests

- **GST.**
  - Intra-state and inter-state supply.
  - Mixed rates in one order.
  - Discount allocation before tax.
  - Shipping tax and the shipping discount.
  - Rounding: the CGST and SGST halves always add up, and the line sums equal the order total.
  - Missing rate while GST is on.
  - GSTIN checksum validation.
  - Invoice sequence: gapless and concurrency-safe, restarting each financial year.
  - Isolation between stores.
  - Invoice PDF contents.
- **Guest checkout.**
  - Disabled by default.
  - The order opens only with the right key, and the key is never stored in clear.
  - Customer-conditioned coupons are refused.
  - The guest COD limit.
  - Throttling.
  - Orders attach after the email is verified, and never across stores.
- **CSV.**
  - Round trip: exporting, then re-importing, changes nothing.
  - Create and update by SKU.
  - Error rows (bad price, unknown attribute or category, duplicate SKU within the file).
  - The dry run writes nothing.
  - Size and row limits.
  - Permissions and isolation.
- **Push.**
  - The FCM client is mocked.
  - Token registration and moving a token to another user.
  - Invalid tokens are removed.
  - Preferences are respected.
  - The right triggers fire.
  - Isolation between stores.
- **In-app payment.** A server-side signature check of the app's verify call: a bad signature is
  rejected.
- **Flutter.** Widget tests for the customisation fields and the payment flow, with the gateway
  mocked.
- **Playwright** (run twice):
  - guest checkout through to the order link;
  - CSV import with a dry run, then apply;
  - a GST invoice shows the tax lines.
