# Phase 8 report — Cart, checkout, Razorpay and orders

Status date: 2026-11-30. Scope as planned in [phase-8-plan.md](phase-8-plan.md).

## Verification

| Area | Result |
| --- | --- |
| Backend | **306 tests pass** on PostgreSQL 17 under RLS (21 new for Phase 8), coverage 93%; ruff clean; no missing migrations; strict OpenAPI export and generated client in sync |
| Web | Typecheck, ESLint, unit tests (44), production builds |
| End-to-end | **53/53 Playwright tests pass, twice in a row** (47 earlier + 6 new in `checkout.spec.ts`) |
| Mobile | `dart format` (CI width) and `flutter analyze` clean; unit and widget tests (23, including a full sign-in → cart → COD checkout → order flow). On the connected phone, every run where the app installed passed 4/4 (see Known gaps for the phone's install prompt). |

## Payment safety (the two rules from the brief)

- **No card data.** Shoppers pay on Razorpay's hosted Checkout. We store only Razorpay's order and
  payment ids, amounts and statuses. Card and UPI details never reach our servers.
- **No secrets in the frontend.**
  - The Razorpay key secret and webhook secret are Fernet-encrypted at rest with
    `PAYMENT_ENCRYPTION_KEY`, which production requires.
  - The admin API is write-only for them: it reports only whether each secret is set.
  - The audit log records which fields changed, never the values.
  - Only the public key id reaches the browser.
- **Payments are confirmed only after verification on the server:**
  - The checkout callback signature (HMAC-SHA256 of `order_id|payment_id`) is checked with a
    constant-time comparison.
  - Webhooks are verified over the raw body with the webhook secret, processed once per event id,
    and must match the order's amount and currency.
  - Tampered, mismatched and replayed requests are refused or have no effect (tests).
- **Development and CI simulator.**
  - `PAYMENTS_SIMULATOR` uses a per-store simulator secret and runs the same verification code.
    Production refuses to start with it enabled.
  - The live Razorpay driver (HTTPS, basic auth, timeouts, amount checks, error handling) is tested
    against a mocked HTTP layer.
  - **No real Razorpay transaction was made**: that needs your Razorpay account keys.

## Delivered

**Cart.**
- Guest carts use an opaque token in an HttpOnly cookie, or a header for mobile clients. Only its
  SHA-256 hash is stored.
- A guest cart merges into the customer's cart on sign-in.
- Prices, shipping and availability are always computed by the server.
- Personalisation values are validated against the product's fields.

**Checkout.**
- One transaction revalidates the cart, snapshots lines and address, and reserves stock. It uses the
  Phase 6 oversell-proof reservations, and bundles reserve their components.
- **COD** commits the stock and confirms the order immediately. A COD limit and on/off switch are in
  store settings.
- **Online** payment opens Razorpay. Unpaid orders are cancelled and their holds released when the
  hold expires (Celery beat).
- A payment that arrives after expiry re-reserves the stock. If the items sold out in the meantime,
  it is refunded automatically.

**Orders.**
- All the statuses from the brief, with a server-side state machine (only valid transitions) and a
  full timeline. Internal notes are hidden from customers.
- Fulfilment and cancellation:
  - Split shipments with carrier, tracking number and an https-only tracking link.
  - Out for delivery, then delivered. COD is marked collected on delivery.
  - Digital-only orders are delivered on payment, which opens their downloads.
  - Cancellation releases or restocks stock to the exact location and batch it came from, and
    refunds if paid. Customers can cancel their own order until it is being prepared.
- Returns, refunds and bulk updates:
  - Returns: request within the store's return window, approve or reject, receive (restocked into
    stock), refund.
  - Partial and goodwill refunds: through the gateway, or recorded manually for COD.
  - Bulk status updates apply only where the transition is valid.
- **Documents:** PDF invoice and packing slip (ReportLab, plain text only).
- **Digital downloads:** for paid orders, streamed with authorisation. There is never a public URL.

**Reviews.** Only customers whose order was delivered can review, once per product. Reviews are
plain text, and staff can hide them. The product page shows the average and the reviews.

**Store admin:**
- Orders list (search, status filter, bulk) and order detail (actions, shipping form, shipment
  updates, timeline and notes, payments, refunds, PDFs).
- Returns queue with confirmations, and review moderation.
- Payments & shipping settings. Secrets are write-only, and the webhook URL is shown.

**Storefront:**
- Add to cart with personalisation, and a header cart count.
- Cart page, and checkout (saved or new address; COD or online; a test-mode label while the
  simulator is active).
- Order pages: status, tracking timeline, shipments, pay now, cancel, return request, downloads,
  invoice. Account links.
- Reviews on product pages.

**Flutter customer app:** add to cart (sign-in required), cart with quantities, cash-on-delivery
checkout to a saved address, and orders with tracking and cancel.

## Found and fixed during Phase 8

- **Returns list.** Its status filter wasn't declared in the API schema, so the generated client
  rejected it (caught by the TypeScript compiler). The schema now declares it.
- **Returns confirmations.** The returns screen had no confirmation after an action, and switching
  the filter mid-request could show a stale list. Each action now confirms, for example "Return …
  is now refunded".
- **Tests updated for the live cart:**
  - The Phase 7 storefront test and the device test checked the old disabled "Add to cart".
  - A substring match was tightened: "Sold out" also matched the "Blue (sold out)" option.
  - Two Phase 8 test expectations were corrected while writing the tests (mobile cart token; the
    out-of-stock path).

## Known gaps

- **Real Razorpay** needs your account keys (Payments & shipping settings) and the webhook set up in
  the Razorpay dashboard. Until then, online payment runs only through the simulator in development
  and CI.
- **Mobile online payment** (the native Razorpay SDK) is not built. The app offers cash on delivery
  and says online payment is available on the website.
- **Checkout and personalisation:**
  - Guest checkout isn't supported: the cart works for guests, but placing an order needs an
    account.
  - The app's cart doesn't support personalisation inputs (the web does).
- **Not built yet:**
  - Manual (staff-created) orders, exchanges, partial payments.
  - A tax breakdown: prices are tax-inclusive.
  - Coupons (Phase 10).
  - Shipping labels and courier integration (Phase 9 logistics).
- **Phone installs.** Your phone (MIUI) asks for confirmation before each USB install, and the
  install is cancelled when nobody taps it (`INSTALL_FAILED_USER_RESTRICTED`). Enabling "Install
  via USB" in Developer options avoids this.
- mypy is not part of the CI gate. Playwright in CI remains non-blocking.
