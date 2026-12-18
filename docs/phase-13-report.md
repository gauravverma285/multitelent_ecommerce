# Phase 13 report: integrations

Status date: 2026-12-18. Scope as planned in [phase-13-plan.md](phase-13-plan.md). The plan's
"As built" notes give the detail of each step.

**Deployed** to eco.atro.in on 2026-12-18 with the owner's approval (code 07a658f; rollback point
5d245ed; database backup eco-db-20261218T1438Z taken just before). All 10 migrations applied,
the 7 new permissions synced, every other site on the shared server answered as before, and the
server reaches every provider host. All new modules are off for existing stores. The seller app
build has not been released yet.

Every provider driver is **built to the provider's published
API and tested against the documented responses. None is verified with live keys yet**, because
the owner has no provider accounts yet. They are off by default and stay off until a store enters
its own keys and "Test connection" passes.

| Integration | Needs a live check with |
| --- | --- |
| Outgoing webhooks, public API | nothing: fully verified locally |
| Shiprocket | a Shiprocket account (no test mode; booking charges the wallet) |
| Delhivery | a Delhivery test (staging) or live token |
| WhatsApp Cloud API | a Meta WhatsApp Business account with approved templates |
| RazorpayX payouts | a RazorpayX account, with the server IP allow-listed |
| Razorpay settlements | live Razorpay keys with settled payments |

## Verification

| Area | Result |
| --- | --- |
| Backend | **520 tests pass** on PostgreSQL 17 under RLS. 59 are new in this phase: integrations 6, webhooks 8, public API 5, Shiprocket 7, Delhivery 6, fulfilment 7, WhatsApp 9, payouts 7, settlements 4. No test touches the network: every provider call goes through one `http.send()`, which the tests replace. ruff (lint and format) is clean, no migrations are missing, and the OpenAPI export and generated client are in sync. `check --deploy` with production settings reports no issues. |
| Web | Typecheck, ESLint and unit tests are clean across the workspace (**93 tests**: api-client 5, sections 28, storefront 12, admin 48). New admin model tests: integrations forms, webhooks, courier, WhatsApp, payouts and settlements. |
| End-to-end | The full Playwright suite passed **twice in a row, 92/92** both times (12.3 min and 11.5 min), with no retries. New: `phase13.spec.ts` (10 tests). They cover the plan with the new modules, integrations forms (secrets never shown back), a signed webhook delivered to a local receiver, a public API key with and without scope, courier settings and the update receiver, the WhatsApp handshake and signature check, payout settings and the RazorpayX signature check, and the go-live checklist with an empty settlements report. No test calls a provider. |
| Android build | `flutter build apk --debug` for the seller app succeeds (courier screens, `url_launcher` for labels, payout details). |
| Mobile | `dart format` (CI width, 57 files) and `flutter analyze` are clean. **88 unit and widget tests** pass (shared package 31, customer app 34, seller app 23). New: seller courier 5, seller payouts 5. |
| CI | All jobs (backend, web, e2e, mobile, docker, API contract) are green on the plan commit and on the commit of every step. |

## Delivered

Commits on `main`, one per step: 307290a, 4ab6ec4, 1cb3701, 4c34121, 1f01e49, 91924c4, 1d09629,
b3d2817, 0d4d839, 7584cb4. The plan is 671d1c0; then comes the report commit.

**1. Integrations foundation** (307290a).
- One place for every provider account, under Settings → Integrations in the admin and in the
  seller API. Each provider describes its own form fields (a registry), so the admin and the
  seller app build their forms from the server.
- Keys are Fernet-encrypted with the existing payments key and returned only as "set" plus
  the last four characters.
- Accounts start as draft. "Test connection" makes a harmless read call, and an account can be
  enabled only after a passing test. Changing keys returns it to draft.
- Every provider call is logged (method, path without query string, status, duration, error
  excerpt) and pruned after 30 days. Permission `integrations.account.manage_settings`.

**2. Outgoing webhooks** (4ab6ec4).
- Module `webhooks`:
  - per-store endpoints (at most 10) for `order.created`, `order.paid`, `order.shipped`,
    `order.delivered`, `order.cancelled`, `refund.created`, product events and `stock.low`;
  - an HMAC-SHA256 signature header and a stable event id for de-duplication.
- Events are written in the business transaction (outbox), so a rolled-back change sends
  nothing. They are retried with back-off by a beat task under a lease, and kept in a delivery
  log with "resend".
- SSRF guard: HTTPS only, public addresses only (pinned after the check), no redirects, 10 s
  timeout.

**3. Public API** (1cb3701).
- Module `public_api`. Keys look like `ck_<10>_<secret>`, scoped (catalog, orders and stock
  read or write, customers read), optionally expiring, and at most 20 active per store.
- A key acts as its creator: each call needs the key's scope and the creator's current
  permission. Disabled creators' keys stop working.
- Served on the store's own domains, with OpenAPI docs at `/api/public/docs` and a per-key rate
  limit (`THROTTLE_PUBLIC_API`, 120/min by default). Orders can only move through
  fulfilment statuses; money is not in the API.

**4. Courier interface and Shiprocket** (4c34121).
- One courier interface (rates, book, pickup, label, track, cancel, NDR) with our own shipment
  statuses.
- Shiprocket driver:
  - token login cached encrypted;
  - pickup location checked by nickname;
  - booking with a clean-up when no courier is assigned;
  - status table covering every documented status id.
- Packed size (length, width, height) on variants, in the editor, CSV and public API.
- "Check rates" on an account, which is free.

**5. Delhivery** (1f01e49).
- Delhivery driver with test (staging) and live hosts:
  - PIN serviceability as the connection test;
  - Surface and Express rates;
  - booking, pickup requests (one open per warehouse), label (PDF link or "print in Delhivery
    One"), tracking, cancel and NDR re-attempt;
  - status mapping from the documented lifecycle tables.

**6. Couriers in fulfilment** (91924c4).
- "Ship with a courier" on the order page: account, quantities, size, rates, book, and an
  optional pickup. Booking happens in three steps, so no courier call holds the order lock. A
  booking that cannot be recorded is cancelled at the courier.
- Cash on delivery amounts are split correctly across parcels.
- Tracking:
  - Push: one receiver on the store's domain, authenticated by each account's own token.
  - Poll: every 2 hours.
  - Courier scans are shown to staff and the customer; final statuses never change.
- Failed delivery, re-attempt, return to origin and "received back" with restock. A
  "Delivery problems" list.
- Optional courier rates at checkout (cheapest or fastest plus a margin) when no shipping zone
  matches, with a 5-second limit, caching and the flat fee as fallback.
- Marketplace sellers book with their own account or the store's (at the pickup location the
  store sets for them).

**7. Seller app: courier** (1d09629).
- Courier accounts in the seller app, with forms built from the provider registry: connect,
  test, enable.
- Dispatch by courier: rates, booking, the courier label (opens the PDF) and cancel before
  pickup. The courier's status and scans appear on the order.
- Manual dispatch is unchanged.

**8. WhatsApp order updates** (b3d2817).
- Module `whatsapp`, Meta Cloud API (Graph v27.0):
  - templates Meta approved;
  - per-event template, language and value mapping for order confirmed, shipped, out for
    delivery, delivered, delivery failed and refund issued.
- Consent by phone number. Customers opt in at checkout (unticked) or on their account page,
  and a STOP reply turns it off. Each event is sent at most once.
- Signed webhook (`X-Hub-Signature-256`) for delivery and read receipts and STOP, plus the
  verify-token handshake. Messages are listed on the order page.

**9. RazorpayX seller payouts** (0d4d839).
- Staff propose payouts from the ledger. Staff with the new approve permission approve them,
  and a Celery task sends each to RazorpayX with a fixed idempotency key and body, so a payout
  is never paid twice.
- Money returns to the seller's balance exactly once when a payout is cancelled, fails or is
  reversed.
- Signed status webhook plus hourly polling. The UTR is recorded and sellers are notified.
- Sellers choose bank account or UPI id in the seller app. Changes are emailed and locked while
  a payout is being paid.
- Manual payouts remain.

**10. Razorpay go-live and settlement reconciliation** (7584cb4).
- A five-step go-live checklist on the payment settings:
  - live keys;
  - enabled;
  - webhook secret;
  - signed webhook received;
  - live payment received.
- Settlement reconciliation from Razorpay's recon API (daily, plus "Fetch now" for up to 31
  days). Orders → Settlements shows:
  - per-settlement gross, refunds, fees, tax and net;
  - payments not settled after N days;
  - unmatched items;
  - monthly fees.

  Each table exports as CSV, protected against formula injection.

**Setup guides** in [docs/integrations/](integrations/): Razorpay, Shiprocket, Delhivery,
WhatsApp and RazorpayX. Each says where to get each key, which address to paste and what "Test
connection" checks.

## Bugs found and fixed during this phase

- **Order of payment status:** a balance payment saved the timeline event before the payment
  status, so it was not seen as fully paid. Fixed in step 2.
- **Seller rates with the store's Shiprocket account** looked up the seller's pickup PIN by
  location name in the store's account. That failed for names that are not the store's own. The
  PIN the store entered for the seller is now used (step 7).
- **RazorpayX:**
  - The fund-account details comparison never matched, so a new fund account would have been
    created every time. Fixed with a prefixed hash key.
  - Payout status matching was hardened: by RazorpayX id, else our reference, and the amount
    must match. The test fake had given every payout the same id, which hid this.
- **Settlements:**
  - A failed "Fetch now" rolled back the error note it saved. The view now answers without
    raising.
  - The entity-id pattern was too strict for real Razorpay ids.
  - Monthly gross now counts payments only, not refunds.
- **Admin forms lost their "saved" message:**
  - the payout settings card was remounted by a `key`;
  - the Payments form was remounted after saving.

  The state is now kept above the form.
- **The Settlements link stayed hidden** locally until `migrate` synced the new permission. This
  is expected behaviour, noted for deployment.
- **E2E:** Node on this machine no longer resolves `*.localhost`, so the API-key test calls
  127.0.0.1 with the store's Host header.
- **Test fixes:**
  - strict locators and an ambiguous ’ in a regular expression;
  - a second test store's slug;
  - expected values in the payouts and settlements tests.

## Decisions

- **No provider accounts, so build to the docs** (owner, 2026-12-17). Keys are entered per store
  (admin) or per seller (seller app), never in server settings. Nothing is called with made-up
  keys: E2E tests save accounts without testing them, and never book, message, pay out or
  fetch settlements.
- **Shiprocket and Delhivery behind one courier interface; WhatsApp only** for messaging (owner).
- **Couriers' tracking receiver path names no courier**, because Shiprocket refuses URLs
  containing "shiprocket", "sr" or "kr".
- **Delhivery labels are never drawn by us.** Delhivery must approve custom labels.
- **WhatsApp consent belongs to the phone number**, not the customer record, so guests can opt
  in. Guests get the store's address, not their private order link, as the "order page link".
- **Payout money leaves the balance when proposed**, not when paid, so it can never be proposed
  twice.
- **A payout that may have reached RazorpayX cannot be cancelled here.** It can only be retried
  with the same idempotency key.
- **Public API keys act as their creator**, so revoking a staff member's access also stops their
  keys.

## Deployment notes

- Migrations to apply (all add tables or columns; each new tenant table has RLS and same-tenant
  triggers):
  - `catalog` 0009 (packed size);
  - `integrations` 0001–0002;
  - `webhooks` 0001;
  - `public_api` 0001;
  - `orders` 0014 (courier shipments);
  - `marketplace` 0003–0004;
  - `whatsapp` 0001;
  - `payments` 0007.
- `sync_permissions` runs after migrate. New permissions:
  - `integrations.account.manage_settings`;
  - `webhooks.endpoint.manage_settings`;
  - `public_api.key.manage_settings`;
  - `customers.customer.view`;
  - `whatsapp.message.view`;
  - `marketplace.payout.approve`;
  - `payments.settlement.view`.

  Only the owner role gets them automatically.
- New beat tasks:
  - `send_due_webhooks` (every minute);
  - `prune_webhook_events` (03:30);
  - `prune_integration_calls` (03:15);
  - `track_courier_shipments` (every 2 hours at :20);
  - `poll_razorpayx_payouts` (hourly at :40);
  - `fetch_razorpay_settlements` (07:30).

  The beat and worker containers must be restarted with the new code.
- Settings:
  - `WEBHOOKS_ALLOW_PRIVATE_TARGETS` must stay off in production (production settings refuse
    it).
  - Optional throttles: `THROTTLE_PUBLIC_API` (120/min), `THROTTLE_COURIER_UPDATES`,
    `THROTTLE_WHATSAPP_WEBHOOK` and `THROTTLE_RAZORPAYX_WEBHOOK` (600/min).
  - No new secrets: keys are encrypted with `PAYMENT_ENCRYPTION_KEY`.
- The server needs outbound HTTPS to:
  - `apiv2.shiprocket.in`;
  - `track.delhivery.com` and `staging-express.delhivery.com`;
  - `graph.facebook.com`;
  - `api.razorpay.com`.
- **RazorpayX only accepts the allow-listed server IP**: the store adds it in RazorpayX.
- All new modules are off by default, so existing stores see no change until they turn one on.
- The seller app (courier accounts, courier dispatch, payout details) needs a new build. The API
  stays compatible with the apps already installed.

## Known gaps (not marked as done)

- **Not verified with live keys:** Shiprocket, Delhivery, WhatsApp, RazorpayX and Razorpay
  settlements. Each needs one sandbox or live check when the owner has the account. Points to
  confirm:
  - Delhivery's PDF label parameter (not in its public reference);
  - the WhatsApp signature formula (assumed Meta's standard `sha256=` HMAC);
  - RazorpayX `mode: "UPI"` for UPI ids and its hex signature;
  - whether Razorpay test keys produce settlement data.
- **No WhatsApp opt-in in the customer mobile app.** It is on the website only.
- **No SMS provider, no other courier aggregators, no automatic KYC or bank verification (penny
  drop), and no money in the public API.** These are out of scope as planned.
- **The E2E suite does not book a courier**, as the plan suggested with a mocked driver, because
  a test-only driver would have had to be enabled in a running server. Booking is covered by
  backend tests against the documented responses instead.
- **New permissions need assigning:** roles other than the owner need the new permissions in
  Access → Roles.
- **The seller app changes are not on devices yet.** They need a new build and have not been
  tried on a phone.
