# Phase 8 plan — Cart, checkout, Razorpay and orders

Status: complete (2026-11-30). See [phase-8-report.md](phase-8-report.md). Decided autonomously per owner instruction.
Source: master prompt §10 "Complete Order Management", §12 (customer: cart, checkout, pay online,
COD, track orders, reviews, returns, order history) and the payment rules:
"Do not collect or store raw card details" and "Never expose payment secrets to frontend".

## Payments (`apps.payments`)

- **Per-store settings.** Razorpay key id (public), key secret and webhook secret, both
  **Fernet-encrypted** with a new `PAYMENT_ENCRYPTION_KEY` (required in production). Plus COD on or
  off and a COD maximum. The API never returns a secret, only whether one is set.
- **Card data never touches us.** The browser runs Razorpay Checkout (hosted). We create the Razorpay
  order server-side, and the shopper pays on Razorpay. We store Razorpay's order and payment ids,
  amount and status only.
- **Verification.**
  - The checkout callback signature (HMAC-SHA256 of `order_id|payment_id` with the key secret)
    is verified server-side before an order is marked paid.
  - The webhook (`payment.captured` / `payment.failed` / `refund.processed`) is verified with the
    webhook secret over the raw body, and processing is idempotent.
  - The amount and currency must match the order.
- **Gateway abstraction.** There are two drivers:
  - `RazorpayGateway`: real HTTPS calls to Razorpay's REST API, with basic auth and timeouts.
  - `SimulatedGateway`: for development and CI only. It is enabled by `PAYMENTS_SIMULATOR=true`,
    and production settings refuse it. It drives the same verification code path, so end-to-end
    tests exercise real signature checks without Razorpay credentials. Live Razorpay calls are
    unit-tested against a mocked HTTP layer; they cannot be exercised here without real keys.
- **Refunds:** through the gateway for online payments. COD refunds are recorded manually.

## Cart and checkout (`apps.orders`)

- **Cart.** A guest cart is identified by an opaque random token in an HttpOnly cookie (or a header
  for mobile). A customer cart belongs to the customer. The guest cart merges on sign-in.
  - Lines are variant plus quantity plus personalisation values (validated against the product's
    customization fields).
  - Prices and availability are always computed live, never trusted from the client.
- **Checkout.** One request does all of the following:
  1. Revalidates the cart: active products, prices, stock.
  2. Snapshots the address and lines into an `Order`.
  3. Reserves stock (the Phase 6 `reserve_many`, all-or-nothing, oversell-proof) under the order
     number, with the store's hold time.
  4. COD: commits the stock immediately, and the order is confirmed.
  5. Online: creates the gateway order and returns the public checkout parameters.
     Unpaid orders are cancelled and their holds released when the hold expires (Celery beat).
- **Totals.** Subtotal, plus shipping (store settings: flat fee, free above a threshold), equals
  total. Prices include tax (GST-inclusive display). A tax breakdown and coupons arrive with
  marketing (Phase 10).

## Orders

- **Statuses** (from §10): `pending_payment`, `confirmed`, `processing`, `packed`, `shipped`,
  `out_for_delivery`, `delivered`, `cancelled`, `returned`, `refunded`, `partially_fulfilled`.
  - A server-side state machine allows only valid transitions.
  - Every change appends to the order **timeline**.
- **Fulfilment.**
  - Shipments (split shipments) carry lines and quantities, a carrier and a tracking number.
    Partial shipment sets `partially_fulfilled`.
  - Delivered is set per shipment or per order.
- **Cancellation.**
  - Before shipping: releases or restocks inventory and refunds if paid.
  - Customers can cancel their own order while it is still `confirmed`.
- **Returns.**
  - The customer requests a return of delivered lines, with a reason.
  - Staff approve or reject, then receive the goods, which go back into stock as Phase 6 `return`
    movements.
  - Then refund. The order becomes `returned` or `refunded`.
- **Documents.** A PDF invoice and a packing slip (ReportLab). Shipping labels come with logistics
  in Phase 9.
- **Notes.** Internal notes stay staff-only; customer notes are visible to the customer.
- **Bulk status updates** apply to selected orders, valid transitions only.
- **Digital downloads.** Once paid, the customer downloads purchased files through an authorised,
  streamed endpoint. Files never have a public URL.

## Reviews

A customer can review a product they received (delivered order), once per product. Rating 1–5 and
plain-text title and body. Staff can hide a review. The product page shows the average and recent
reviews.

## Store admin and storefront

- **Admin:**
  - Orders list (status, payment and search filters; bulk status), order detail (timeline, lines,
    addresses, payments, shipments, returns, notes, documents), and returns queue.
  - Payment, COD and shipping settings (secrets are write-only).
  - Review moderation.
- **Storefront:**
  - Add to cart on product pages (with personalisation), cart page, and checkout (saved or new
    address; COD or online).
  - Razorpay Checkout in the browser, or the simulator in development.
  - Order confirmation; account orders list and detail with tracking timeline and shipments;
    cancel, return request and downloads; reviews on product pages.
- **Flutter customer app:** cart, COD checkout, and orders with tracking. Online payment in the app
  (the native Razorpay SDK) is listed as a gap, because it can't be verified without live
  credentials.

## Tests

- **Backend:**
  - Cart pricing and merge.
  - Checkout revalidation and stock reservation, including a concurrency race on the last unit.
  - Signature verification, including tampered or replayed requests and wrong amounts.
  - Webhook idempotency.
  - State machine, shipments, cancellation, returns with restock, and refunds.
  - Reviews eligibility.
  - Downloads authorisation and tenant/customer isolation.
  - Secrets never returned by the API.
- **Web unit tests:** cart and checkout helpers.
- **Playwright:** guest cart → sign-in merge → checkout with COD → admin ships, then delivers →
  customer sees tracking, requests a return → admin receives and refunds; online payment through
  the simulator; review after delivery.
- **Flutter:** widget tests (cart and COD checkout) and an on-device run.
