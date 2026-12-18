# End-to-end smoke tests (Playwright)

These tests drive real browsers against a **running** stack; they do not start servers.

## Without Docker

1. Backend (`backend/.env` from `.env.example`, plus a file email backend):

   ```sh
   # backend/.env
   TRUST_X_FORWARDED_HOST=true
   EMAIL_URL=filemail://
   EMAIL_FILE_PATH=/absolute/path/to/mail   # an explicit path; URL parsing drops Windows drive letters

   cd backend
   DATABASE_URL=postgres://commerce_migrator:...@127.0.0.1:5432/commerce_dev uv run python manage.py migrate
   SEED_PASSWORD='Dev-Pass-2026!' uv run python manage.py seed_dev
   uv run python manage.py runserver 127.0.0.1:8000 --noreload
   ```

   Also set `THROTTLE_AUTH_LOGIN=1000/min`, `THROTTLE_AUTH_PASSWORD=1000/hour` and
   `THROTTLE_AUTH_REGISTER=1000/hour`: the suite signs in, registers and resets passwords far more
   often than the production limits (20/min, 10/hour per IP) allow.

   `--noreload` matters when `USE_LOCMEM_CACHE=true`: the reloader would run a second process
   with its own cache.

2. Web apps:

   ```sh
   cd web/apps/storefront && DEV_API_ORIGIN=http://127.0.0.1:8000 INTERNAL_API_URL=http://127.0.0.1:8000 pnpm dev
   cd web/apps/admin      && DEV_API_ORIGIN=http://127.0.0.1:8000 pnpm dev
   ```

3. Tests:

   ```sh
   cd web/e2e
   pnpm exec playwright install chromium   # once
   E2E_MAIL_DIR=/absolute/path/to/mail E2E_PASSWORD='Dev-Pass-2026!' pnpm e2e
   ```

## With Docker Compose

Point the suite at Nginx instead:

```sh
E2E_STORE_ORIGIN_TEMPLATE='http://{slug}.localhost' \
E2E_ADMIN_ORIGIN_TEMPLATE='http://{slug}.localhost' \
E2E_MAILPIT_URL=http://localhost:8025 \
pnpm e2e
```

Verification emails are read from Mailpit's API (`E2E_MAILPIT_URL`) or from the file email
backend directory (`E2E_MAIL_DIR`).

## What is covered

| Spec | Flows |
| --- | --- |
| `admin.spec.ts` | Console sign-in/out with platform-only permissions; store credentials rejected on the console; store owner sign-in, reload persistence, account page, sign-out; generic wrong-password error; owner of one store rejected by another; a session on one store is not valid on another; protected-page redirect; internal route groups return 404 |
| `console.spec.ts` | Phase 2 console: overview; create plan with a module; create store → owner invitation email → set password → owner signs in → plan visible → module enabled; custom domain DNS record + failed verification; support ticket with internal note (hidden from the store); published announcement shown in store admin; suspension takes the store offline and is audited; MFA enrol → sign in with code → turn off |
| `access.spec.ts` | Phase 3: owner creates a role and invites staff → invitation accepted → only granted sections visible and API refuses the rest; deny exception removes access immediately; owner cannot change own access; disabling signs the person out; console invites platform staff with a limited platform role |
| `growth.spec.ts` | Phase 10: fresh store on a plan with the POS and AI modules; stock in a warehouse and a shop; owner creates a 15% code in Marketing (one use per customer) and an automatic 10% flash sale with a badge; customer sees the sale note on the product page and the automatic offer in the cart, an invalid code is refused, the better code replaces the automatic offer, COD checkout shows the discount on the order; staff ring up two items at the till by SKU (flash sale applies), cash with change, receipt is a PDF, stock leaves the shop only; Phase 12: the till needs an open shift (opened with a float), the printable receipt page (80 / 58 mm) shows the store and change, one item is refunded at the till from the sale number, and closing the shift shows the expected cash and the variance; analytics list both channels, the coupon and the combined net sales; the product editor says the AI assistant is not set up (no API key in development) |
| `email-settings.spec.ts` | Store email (SMTP): an internal host is refused, the Gmail preset fills the server, credentials save, the password is never shown back, and the store stays on the platform sender (nothing is sent) |
| `templates.spec.ts` | Built-in templates: owner opens the gallery from Online store, sees all 8 templates, previews Bloom with its own theme and artwork, switches to the About page and to mobile width, preview links are inert, applies it after the confirmation; the pages list shows the template's pages in draft |
| `template9.spec.ts` | Template 9 Cozy Artisan: the demo store previews it with its own catalog and no template artwork; the second store applies it, finds the editable Bento grid section, publishes the home page and theme; the storefront shows the artisan look at 1440, 1280, 768, 390 and 360 px with no horizontal overflow, blank image frames that keep their size, the phone drawer menu, and the artisan look on app pages; the demo store is unaffected |
| `marketplace.spec.ts` | Phase 9: console creates a plan with the multi-vendor module and a fresh store; owner sees the marketplace off (button disabled, `/sell` closed) until enabling the module and switching the marketplace on; seller applies on `/sell`; owner opens the application (bank account masked) and approves; seller sets a password from the invitation email; seller lists a product through the seller API (hidden until approved), owner approves it; product page shows "Sold by" linking to the seller page; customer registers and buys (COD); seller sees only the delivery area, accepts (full address), dispatches with a courier tracking link; owner sees the seller order, a label PDF link, marks delivered; payout above the available balance refused, exact payout recorded; seller balance shows paid out; customer rates the seller once and the seller page shows the rating |
| `phase11.spec.ts` | Phase 11: owner saves GST registration in Tax settings (state read from the GSTIN) and allows guest checkout; a guest checks out without an account (COD refused at the guest limit), pays online through the simulator, sees "Includes GST"; the private order link opens in a fresh browser with its invoice PDF, a wrong key shows nothing; admin sees the guest order with a tax invoice number and the CGST/SGST split; a CSV import is checked first (new, update and a row error by row and column, nothing changed yet), then applied. GST and guest checkout are switched off again afterwards |
| `phase16.spec.ts` | Phase 16: owner writes the refund policy from its template in Admin → Policies, publishing is refused while `[[...]]` details are left, then the filled-in policy is saved and published; the storefront serves it at `/policies/refund` and links it from the footer; an unpublished policy returns 404. The policy is unpublished again afterwards. A new shopper deletes their account at `/account/delete`: a wrong password is refused, the right one deletes it, and the old password no longer signs in |
| `phase12.spec.ts` | Phase 12: the owner takes a phone order in Admin → Orders → New order (product search with available stock, live total, delivery address, payment link); the order waits for payment with "Order created by the store."; the customer opens the private link from the email and pays with the store's online checkout (simulator); the admin then shows the order confirmed. Partial payments: a made-to-order product with a 40% deposit is ordered with a payment link; the customer pays the deposit from the emailed link, the admin's "Create shipment" is refused while the balance is due, then the customer pays the balance and the payment schedule shows nothing due. Exchanges: with exchanges allowed, a signed-up customer orders cash on delivery; after delivery they ask on the order page for an exchange (same item); the admin approves it on Returns (replacement order created and confirmed), receives the item ("exchanged"), and the customer follows the link to the replacement order. Count sheets: a frozen count of one item in Inventory → Count sheets; an adjustment is refused while it is open; the item is scanned, then its count corrected and saved; the review shows the difference, and applying sets stock to the counted quantity. Recently viewed: a guest's views show on the next product page (without the product being viewed) and on the cart, newest first; after signing up the account page lists them (the browser list is emptied), another browser signed in to the same account sees them, and "Clear history" empties both |
| `phase13.spec.ts` | Phase 13: the owner opens Settings → Integrations; with no provider module on, the page lists no accounts and says services appear when their module is turned on. Webhooks: a fresh store on a plan with the Webhooks module sees "Webhooks are off" until the module is turned on, adds an endpoint (a receiver the test starts on 127.0.0.1), copies the secret shown once, sends a test event and creates a product; the receiver verifies both HMAC signatures (and rejects a wrong secret), and the delivery log shows the product event delivered with its payload. Public API: the same store sees "The public API is off" until the module is on, creates a key with `catalog:read` and `orders:read` (shown once), and a separate HTTP client reads products on the store domain with it; writing gets 403 naming `catalog:write`, no key gets 401, the docs page loads, and after the key is revoked in the admin the call gets 401. Couriers: "Connect Shiprocket" appears only once the Couriers module is on; the owner saves an account (not tested, so Shiprocket is never called), it stays a draft that cannot be enabled, "Check rates" stays hidden, the password is never returned by the API, and the product editor saves weight and packed size (cm). Delhivery: offered with test and live modes; a test-mode account is saved with its pickup name, PIN and services (not tested, so Delhivery is never called) and the token is never returned. Couriers in fulfilment: the owner saves Courier settings (turning on checkout rates without a default account is refused), sees the tracking update address and the Delhivery account's update token behind "Show"; the store's `/api/v1/store/courier-updates` refuses a wrong token (401) and ignores an unknown parcel; Orders → Delivery problems is empty. No parcel is booked (that would call a courier with made-up keys: booking, tracking, failed deliveries and returns are covered by the backend tests). WhatsApp: with the WhatsApp module on, the owner saves a Meta Cloud API account (not tested, so Meta is never called; the token and app secret are never returned), picks it in "WhatsApp order updates", turns on "Order confirmed" with a template and one value and saves; the card warns the account is not enabled, the verify token shows behind "Show", the store's `/api/v1/store/whatsapp-webhook` handshake gives 403 for a wrong verify token and echoes the challenge for the right one, and an unsigned POST gets 401. No message is sent (sending, receipts and STOP are covered by the backend tests). RazorpayX payouts: with the marketplace on (the plan includes Multivendor), the owner saves a RazorpayX Payouts account (not tested, so RazorpayX is never called; the key and webhook secrets are never returned), chooses it in Marketplace → Payouts with a ₹1000 minimum and NEFT; the page warns the account is not enabled and offers no "Propose payouts", and the store's `/api/v1/store/razorpayx-webhook` refuses a wrong `X-Razorpay-Signature` (401). No payout is sent (proposing, approval, idempotent sending, webhooks and reversals are covered by the backend tests). Razorpay go-live: the owner saves test keys and a webhook secret in Payments & shipping; the go-live checklist shows test mode, "Webhook secret saved" done and the live steps to do, and the API never returns the secret; Orders → Settlements shows the empty report and its CSV export returns the header row. "Fetch now" is not pressed (it would call Razorpay with made-up keys; fetching and matching are covered by the backend tests). The API-key client reaches `*.localhost` store hosts through 127.0.0.1 with the Host header |
| `phase14.spec.ts` | Phase 14: loyalty points. A fresh store on a plan with the Loyalty module sees "Loyalty points are off" until the module is on, sets 2 points per ₹100 and a 50-point first-order bonus (the page explains a ₹1,000 order earns 20 points, 2% back), and sells a ₹500 product with cash on delivery and a 7-day return window. A customer signs up, sees "Earn 10 points once delivered" on the product page and in the cart, and orders; once the store delivers, the account page shows 60 pending points and 0 to spend, with both entries in the history. The owner finds the customer in Marketing → Loyalty points (totals: 0 to spend, 60 pending), sees the pending entries, is told the customer has only 0 points when removing 5, adds 25 with a reason, and the customer then has 25 to spend with that reason in their history. The return window passing, refunds, expiry and concurrency are covered by the backend tests |
| `checkout.spec.ts` | Phase 8: stocked product + shipping fee set through the admin API; guest adds 2 to cart (header count, server total incl. shipping), registers, guest cart merges, checkout with a new address and cash on delivery, order confirmed and cart emptied; admin finds the order, marks packed, ships with carrier/tracking, marks delivered (COD collected), invoice is a PDF; customer sees Delivered and the carrier in the timeline, requests a return, writes a review; admin approves, receives and refunds the return; second order paid online through the simulator (server-verified signature) |
| `shopping.spec.ts` | Phase 7: catalog set up through the admin API; category page lists products, attribute filter in the URL, clear, price sorts, BreadcrumbList JSON-LD; product page switches variant price and availability (sold-out option), add-to-cart disabled, canonical + Product JSON-LD offers; header search; sitemap.xml; builder page shows hand-picked products linking to the product page; signed-out wishlist prompt, register, save / view / remove wishlist; address book with PIN validation, +91 normalisation and default address |
| `inventory.spec.ts` | Phase 6: owner creates a warehouse and a store and an active product (public availability: out of stock); supplier with a price list; purchase order prefilled with the supplier price, placed and received (public availability: in stock, quantity hidden); stock card opened by scanning the SKU, adjustment, over-removal refused; transfer dispatched and received (stock per location checked); reports: valuation, movement filter, CSV export |
| `catalog.spec.ts` | Phase 5: owner defines a variant + filterable dropdown and a required searchable text attribute (unsupported settings disabled); builds a category tree, assigns attributes, own subtree not offered as parent; creates a variable product (inherited attributes, generated variants, per-variant price), draft hidden from the public API, activates it, public detail has variants/specifications and no cost, attribute filter + search find it; field-level validation errors; bulk archive removes it from the store |
| `builder.spec.ts` | Phase 4: console publishes a template from starter content; store applies it to drafts; editor edits the hero (live canvas + autosave), keyboard drag-and-drop reorder, adds a video, mobile preview width; publish → storefront renders it; hide-on-mobile verified on real desktop and phone viewports; image upload into a section; theme color published to the storefront; newsletter signup |
| `storefront.spec.ts` | Each host renders its own store; unknown host refused; customer register → email verification link → verified → sign out → sign in; a customer of one store does not exist in another; weak password field error |

Tests create unique emails, so they can be re-run against the same database.
