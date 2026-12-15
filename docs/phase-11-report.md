# Phase 11 report — Customer essentials

Status date: 2026-12-15. Scope as planned in [phase-11-plan.md](phase-11-plan.md). Deployed to
eco.atro.in on 2026-12-15 with the owner's approval (commit cd572d1), with push notifications
enabled: all nine Phase 11 migrations applied, the Celery worker obtains a Firebase access token,
and the other sites on the shared server answered as before. The release APKs built for
eco.atro.in (with their own launcher icons) were installed on the owner's phone; after sign-in the
customer app registered its device on production and a test push from the server arrived.

## Verification

| Area | Result |
| --- | --- |
| Backend | **393 tests pass** on PostgreSQL 17 under RLS (40 new: GST 17, guest checkout 7, CSV 10, push 6); ruff clean; no missing migrations; OpenAPI export and generated client in sync |
| Web | Typecheck, ESLint and unit tests (46) clean across the workspace |
| End-to-end | Full Playwright suite twice: run 1 had 68 passed, 1 failed, 3 not run; run 2 had 72 passed. The failure was in `access.spec.ts`: two tests clicked a newly added staff member in a list that, after many local runs, has more than one page. Those tests and the console staff test now search first, like the first test already did. `access.spec.ts` then passed 5/5 twice. `phase11.spec.ts` 3/3. |
| Mobile | `dart format` (CI width) and `flutter analyze` clean; **48 unit and widget tests** (14 new: in-app payment 6, push 8); debug APKs of both apps build with the Razorpay and Firebase plugins; push checked on a real phone with the Firebase project (below) |

## Delivered

**1. GST tax engine and tax invoices.**
- Prices stay tax-inclusive. For each line:
  - taxable value = net × 100 / (100 + rate), rounded half-up;
  - tax = net − taxable;
  - within the store's state, CGST + SGST (the halves always add up);
  - to another state, IGST;
  - for supply abroad, place of supply "96".
- Discounts are allocated before tax. Shipping is taxed at the store's shipping rate (18% by
  default), after any shipping discount.
- Rates: 0, 0.25, 3, 5, 12, 18, 28 or 40%. They are set on the product or on its category (the
  nearest category wins), each with an HSN code.
- While GST is on, checkout refuses carts with products that have no rate. Staff see which
  products need one (Tax settings, and a POS message naming them).
- GSTIN validation includes the checksum. The store's state comes from its GSTIN.
- Buyers may add a business GSTIN at checkout; it is printed on the invoice.
- Tax invoice PDF: seller and buyer GSTINs, place of supply, HSN, taxable value and tax per line,
  totals, amount in words.
- Invoice numbers are `{prefix}/{financial year}/{00001}`: gapless per Indian financial year and
  safe under concurrent confirmations (test). They are given when an order is confirmed (online
  payment, COD and POS).
- Analytics: a GST report by rate and state, with a GST CSV export; the orders CSV has invoice and
  tax columns.
- Off by default. A store turns it on in Admin → Settings → Tax (GST).

**2. Guest checkout.**
- Off by default (Admin → Settings → Checkout). When on, shoppers check out with an email address
  and no account.
- The order opens through a private link (`/order/{number}?key=…`). Only a hash of the key is
  stored. The emailed link has its own key, created inside the email task, so no raw key goes
  through the message broker.
- From the link a guest can pay, follow the order and download the invoice and digital files.
  Guests cannot cancel or return through the account endpoints.
- Limits:
  - at most 5 guest orders per email per hour;
  - throttled endpoints;
  - cash on delivery for guests only up to a separate limit (default 0, i.e. no COD for guests);
  - discount codes restricted to customers are refused.
- When the guest later verifies an account with the same email in the same store, their orders
  join that account.

**3. Product CSV import / export** (Admin → Catalog → Import / export).
- Export: one row per variant, with prices, options, attributes, category and GST. Spreadsheet
  formula injection is neutralised.
- Import:
  - runs in the background;
  - a dry run checks every row inside a rolled-back transaction, and reports new, updated,
    unchanged, and errors by row and column;
  - nothing changes until the owner presses Import;
  - rows match by SKU, then by `handle` (the product slug);
  - products with errors are skipped and can be downloaded as a CSV of their rows.
- Limits: 5 MB and 20,000 rows. Bundles are refused.
- New permissions `catalog.product.export` and `catalog.product.import`.

**4. Customer app: personalisation and in-app payment.**
- Product page: the product's personalisation fields, with required and length checks; server
  errors appear on the field. The cart and order show the entered values.
- Checkout offers Pay online next to cash on delivery (respecting the COD limit):
  - the server creates the Razorpay order;
  - the native `razorpay_flutter` sheet collects the payment;
  - the result goes to `verify-payment`, where the signature is checked. The app never marks an
    order paid itself.
- In development the backend simulator pays instead (no keys, no money).
- A cancelled or failed payment leaves the order awaiting payment, with **Pay now** on the order
  page.
- R8 keep rules are added for release builds.

**5. Push notifications (FCM).**
- **Server:**
  - device tokens are kept per store, app and token; a token moves to whoever signs in last on
    the phone, and each person keeps at most 10 devices;
  - preferences are per person and category;
  - sending uses FCM HTTP v1 with a service account (`FCM_CREDENTIALS_FILE`); unset means no
    pushes and no errors;
  - each push goes out from a Celery task after commit, at most once per event and person
    (`PushLog`);
  - tokens that FCM reports as unregistered or invalid are deleted; temporary FCM errors retry.
- **Customer pushes:** order confirmed, shipped (and partly shipped), out for delivery, delivered,
  cancelled, return approved or rejected, refund issued.
- **Seller pushes:** new order to accept, payout recorded.
- **Apps:**
  - Firebase is configured from `--dart-define` values (README); without them push is off and the
    apps work as before;
  - after sign-in the app asks permission, registers the token and follows token refreshes;
  - before sign-out the token is removed;
  - tapping a notification opens the order (customer) or the Orders or Earnings tab (seller);
  - a notification that arrives while the app is open shows as a bar with View;
  - a Notifications settings screen in both apps.

## Bugs found and fixed during this phase

- **Tax settings "saved" message never showed.** Saving remounted the form, which dropped the
  message, so the owner could not tell the save worked. Found by the new end-to-end test. Fixed:
  the form stays mounted and shows the stored values.
- **CSV import could blank a product name.** A variant-only row (empty name) overwrote the
  product's name. Product columns now come from the product's first row that has a name.
- **Guest key in the task queue.** The first version queued the guest's order key to the email
  task. Now the task creates its own email key, and no raw key is queued.
- **Customer app: second message waited behind the first.** After a cancelled payment, the
  "Payment received" message after Pay now stayed hidden behind the earlier "Payment cancelled"
  one. The new message now replaces the old one.

## Known gaps (not marked as done)

- **GST:**
  - no credit notes for returns;
  - no e-invoicing (IRN / QR from the GST portal) and no e-way bills;
  - no TCS for marketplace sellers;
  - **an accountant has not yet reviewed a sample invoice**: owner input needed before a store
    relies on it.
- **Push is verified on one phone, locally.** With the owner's Firebase project
  (`commerce-platform-18742`) and the local backend, on an Android 14 phone:
  - customer "order confirmed" and "has shipped" notifications arrived, and tapping one opened
    the order;
  - the seller's "new order to accept" arrived, and tapping it opened the Orders tab.

  The payout, return and refund pushes use the same path but were checked only by automated tests.
- **Production key handling.** `deploy/eco/docker-compose.yml` mounts the host folder
  `/opt/eco-commerce-secrets` read-only at `/run/secrets/eco` in the backend, worker and beat
  containers. The service-account JSON lives only there (owned by the container's `app` user,
  mode 0400) and in the owner's local folder, never in git.
- **The apps use the FCM registration-token API**, which the newest Firebase SDK marks as
  deprecated in favour of installation-ID registration. The server sends to tokens; moving both
  sides to installation IDs is a later change.
- **No iOS push** (needs an Apple developer account), and **no push marketing campaigns**
  (Phase 14).
- **In-app payment has not been run with real Razorpay keys on a phone.** It is tested with the
  simulator and widget tests. An external-wallet result is treated as "not yet paid" until
  Razorpay's webhook confirms it.
- **The mobile app has no guest checkout.** Shoppers sign in to order in the app; guest checkout
  is on the website.
- **Personalisation fields are text and multi-line text only**, the two kinds the catalog
  supports. The plan mentioned a "choice" kind, which does not exist yet.
- **CSV:**
  - export is built in one request (fine for the 20,000-row scale, not streamed);
  - import does not handle images, bundles, stock levels or categories that don't exist yet
    (the category must exist).
