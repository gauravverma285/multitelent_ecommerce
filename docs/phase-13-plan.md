# Phase 13 plan: integrations

Status: **built** (2026-12-18; see [phase-13-report.md](phase-13-report.md)), not deployed. Planned 2026-12-17 when the owner asked for this phase to start. Source:
[roadmap-next.md](roadmap-next.md) § Phase 13.

## Owner decisions (2026-12-17)

- **Couriers:** both Shiprocket and Delhivery, behind one courier interface.
- **Messaging:** WhatsApp Cloud API (Meta). No SMS provider in this phase.
- **Accounts:** none yet. Every integration is configured at runtime. A store enters its own keys
  in the admin, and a marketplace seller can enter their own courier keys in the seller app.
  Nothing is hard-coded and nothing is read from server environment variables.
- **No account yet, so build to the docs.** Each driver is written against the provider's current
  official API documentation and tested with mocked responses taken from that documentation. Each
  driver stays switched off until a store saves keys and passes "Test connection". The report lists
  every driver as **"built to the published API, not yet verified with live keys"** until the owner
  tries it with a real account. It is not marked as working before that.

## Principles

- **Off by default.**
  - New modules: `webhooks`, `public_api`, `couriers` and `whatsapp`. Automatic seller payouts sit
    inside `multivendor`.
  - A store that turns nothing on sees today's behaviour: manual shipments, manual payouts and
    email and push only.
- **Secrets never leave the server.**
  - Every key, token and secret is Fernet-encrypted at rest with the existing payments crypto
    (`PAYMENT_ENCRYPTION_KEY`, MultiFernet), so there is no new secret to back up.
  - APIs return only "set / not set" and the last four characters. Logs and call records redact
    secrets.
- **Credentials are verified before use.** Every account has a "Test connection" action that makes
  a harmless read call (login, balance or profile). An account can be enabled only after a
  successful test.
- **Outbound HTTP is guarded.**
  - Timeouts on every call.
  - Provider base URLs are fixed in code: test or live mode chooses between them, and the user
    never types a URL.
  - The only user-supplied URLs are outgoing webhook endpoints. They use HTTPS and pass a
    private-address check (SSRF), as store SMTP hosts do.
- **Inbound webhooks are verified.**
  - Each provider's own signature scheme is checked: HMAC for Razorpay and RazorpayX,
    `X-Hub-Signature-256` for WhatsApp, a shared token header for couriers.
  - Each account has its own unguessable callback path.
  - Duplicate deliveries are ignored, and replays change nothing.
- **Polling backs up webhooks.** Courier tracking and payout status are also polled by a beat
  task, so a missed webhook only delays an update.
- **The server decides money.** Courier rates at checkout are re-quoted on the server when the
  order is placed. Payout amounts come from the ledger, never from the client.
- **Tenant isolation everywhere.** Every new model is a `TenantOwnedModel` under RLS with
  same-tenant triggers, and the tests check isolation between stores. Seller-owned courier accounts
  are visible only to that seller and the store's staff.
- **No deployment** without the owner's approval.

## Order of work

| Step | Item | Needs an account to verify live |
| --- | --- | --- |
| 1 | Integrations foundation (accounts, encryption, test connection, call log) | no |
| 2 | Outgoing webhooks | no |
| 3 | Public API with scoped keys | no |
| 4 | Courier interface and the Shiprocket driver | Shiprocket |
| 5 | Delhivery driver | Delhivery |
| 6 | Couriers in fulfilment: booking, labels, pickup, tracking, NDR / RTO, rates at checkout | courier |
| 7 | Seller app: courier account and dispatch through a courier | courier |
| 8 | WhatsApp Cloud API: order and delivery updates, opt-in and opt-out | Meta WhatsApp Business |
| 9 | RazorpayX automatic seller payouts | RazorpayX |
| 10 | Razorpay go-live checklist and settlement reconciliation | Razorpay live |

Steps 1–3 can be fully verified locally. Steps 4–10 are verified against mocked provider
responses only.

## 1. Integrations foundation

New app `apps/integrations`.

- **Model `IntegrationAccount`:**
  - tenant;
  - optional `seller` (null means the store's own account);
  - `provider` (`shiprocket`, `delhivery`, `whatsapp_cloud`, `razorpayx`);
  - `mode` (`test` / `live` where the provider has a sandbox);
  - `label`;
  - `credentials_enc` (encrypted JSON);
  - `settings` (non-secret JSON such as pickup location or template mapping);
  - `status` (`draft`, `active`, `error`, `disabled`);
  - `last_checked_at` and `last_error`;
  - `callback_token` (random, used in the inbound webhook path).
- **Model `IntegrationCall`:** the last N calls per account, keeping method, path, status code,
  duration and an error summary. It never stores bodies that carry secrets. Calls older than
  30 days are pruned by beat.
- **Provider registry in code.** Each provider defines:
  - its credential fields (name, label, secret or not, help text);
  - its settings fields;
  - a `check()` implementation.

  The admin form is built from this definition, so the UI needs no per-provider code.
- **API:**
  - `/admin/integrations` to list, create, update and delete accounts and to run "test";
  - `/seller/integrations`, the same API limited to the seller's own courier accounts and
    available only when the store allows it.
- **Admin page:** "Integrations" under Settings.
- **Permissions:** `integrations.account.view` and `integrations.account.manage` (see "As built").
- **Tests:**
  - encryption round trip;
  - secrets are never serialised;
  - tenant and seller isolation;
  - an account cannot be activated without a passing check.

**As built (2026-12-17):**

- **Permission:** one permission, `integrations.account.manage_settings`. The plan named two
  (view and manage), but the RBAC vocabulary has no `manage` action, and seeing the account list
  without managing keys has no use. It covers every integration account screen.
- **Status flow:**
  - New accounts start as `draft`.
  - "Test connection" records the result.
  - Enabling needs a passing test.
  - Changing keys or mode returns the account to `draft` and drops cached provider tokens.
  - A failed test on an active account, or a driver's `mark_error`, sets `error`; a passing test
    restores it.
- **API:**
  - `GET /integrations/providers`;
  - `GET/POST /integrations/accounts`;
  - `GET/PATCH/DELETE /integrations/accounts/<id>`;
  - `POST …/test`;
  - `GET …/calls`.

  The same API exists under `/api/v1/admin` (store; `?owner=store|sellers|all`) and under
  `/api/v1/seller` (own accounts, seller-enabled providers only).
- **HTTP:** a single `http.send()` (urllib, HTTPS only, no redirects, timeouts). Tests replace
  it, so no test touches the network. The call log stores the method, the path without the query
  string, the status, the duration and an error excerpt.
- **Housekeeping:**
  - The beat task `prune_integration_calls` runs daily at 03:15 and drops call logs older than
    30 days.
  - `rotate_encryption_keys` includes `IntegrationAccount.credentials_enc`.
- **Providers:** none are registered yet. The admin page (Settings → Integrations) lists accounts
  and shows "No services are available yet" until steps 4, 5, 8 and 9 add drivers.

## 2. Outgoing webhooks (module `webhooks`)

- **Models:**
  - `WebhookEndpoint`: url, description, events (list), `secret_enc`, active, and a
    consecutive-failure count.
  - `WebhookDelivery`:
    - endpoint, event, event id;
    - payload;
    - status (`pending`, `succeeded`, `failed`, `gave_up`);
    - attempts and `next_attempt_at`;
    - last response code and a response excerpt (first 500 bytes).
- **Events:**
  - `order.created`, `order.paid`, `order.shipped`, `order.delivered`, `order.cancelled`;
  - `refund.created`;
  - `product.created`, `product.updated`;
  - `stock.low`.

  Each event is emitted once, on commit, from the existing services.
- **Signature:**
  - Header `X-Commerce-Signature: t=<unix>,v1=<hex HMAC-SHA256 of "t.body">`.
  - Also `X-Commerce-Event` and `X-Commerce-Delivery`, which receivers use for idempotency.
  - Documented with verification snippets in Python and Node.
- **Retries:**
  - Celery task with back-off of 1 min, 5 min, 30 min, 2 h, 6 h, 12 h and 24 h (8 attempts in
    total).
  - Any 2xx counts as success. Redirects are not followed, and the timeout is 10 s.
  - An endpoint is disabled automatically after 20 consecutive failed deliveries, and the owner is
    emailed.
- **Admin:**
  - endpoints list and form, with the secret shown once on creation and rotatable;
  - "Send test event";
  - delivery log with filters and "Resend".
- **Permissions:** `webhooks.endpoint.manage`.
- **Tests:**
  - signature vector;
  - retry schedule;
  - SSRF block;
  - auto-disable;
  - one event per commit;
  - tenant isolation;
  - resend.

**As built (2026-12-17):**

- **App and permission:** new app `apps.webhooks`, module `webhooks` (off by default), permission
  `webhooks.endpoint.manage_settings`.
- **Outbox:** `WebhookEvent` and one `WebhookDelivery` per subscribed endpoint are written in the
  business transaction, so a rolled-back change sends nothing. The first attempt is queued on
  commit, and beat `send_due_webhooks` runs every minute for retries. A claimed delivery holds a
  2-minute lease, so two workers never send it at once.
- **Hooks:**
  - The order timeline helper (`orders.services._event`) covers `order.created`, `order.paid`,
    `order.delivered` and `order.cancelled`. `order.paid` fires on the payment event that
    completes payment, or at creation for till sales, never on unrelated later events.
  - `create_shipment` emits `order.shipped` and `_refund` emits `refund.created`.
  - `save_product`, `duplicate_product` and `bulk_update` emit the product events.
  - `inventory._apply` emits `stock.low` when total available stock crosses the store-wide
    threshold downwards. Per-location reorder rules are not used for this event.
- **Once-only events:** `order.*` and `refund.created` carry a key (`order.paid:<id>`). Pruning
  after 30 days keeps keyed rows with an empty payload, so they never fire twice.
- **Order of payment status:** `_settle_installment` now saves the payment status before writing
  the timeline event, so a balance payment is seen as fully paid.
- **SSRF guard:**
  - HTTPS only.
  - No IP literals, localhost or credentials in the URL.
  - Every resolved address must be public, and the connection is pinned to the checked address
    (TLS verifies the host name).
  - No redirects; 10 s timeout.
  - `WEBHOOKS_ALLOW_PRIVATE_TARGETS` (on in development, refused by production settings) allows
    a local receiver for tests.
- **Headers:** `X-Commerce-Event`, `X-Commerce-Event-Id` (stable across resends, used for
  de-duplication), `X-Commerce-Delivery` and `X-Commerce-Signature`.
- **Limits:** at most 10 endpoints per store. The delivery log lists the last 200 deliveries.
  Product deletions send no event.

## 3. Public API (module `public_api`)

- **Model `ApiKey`:**
  - name;
  - prefix (`ck_live_` + 8 characters, shown in lists);
  - a hashed secret (SHA-256; the full key is shown once);
  - scopes;
  - `last_used_at`, `expires_at` (optional) and `revoked_at`;
  - created_by.
- **Authentication:**
  - `Authorization: Bearer ck_live_…` resolves the tenant from the key itself, not from the
    host.
  - Requests run under that tenant's RLS context.
  - Expired or revoked keys get 401.
- **Scopes:**
  - `catalog:read`, `catalog:write`;
  - `orders:read`, `orders:write` (status updates and shipments only, no money changes);
  - `inventory:read`, `inventory:write`;
  - `customers:read`.

  A missing scope gets 403.
- **Endpoints:** `/api/public/v1/…`, a stable versioned subset:
  - products and variants (list, get, create, update);
  - stock levels (get, adjust);
  - orders (list, get, add shipment, update status);
  - customers (list, get).

  They reuse the existing services, so business rules stay identical.
- **Rate limit:** 120 requests per minute per key (DRF throttle on Redis), with `Retry-After`.
- **Docs:** a separate OpenAPI schema with its own docs page at `/api/public/docs`. It is
  generated by drf-spectacular with unique component names.
- **Rotation:** create a new key, then revoke the old one. Both work during the overlap, and the
  admin shows `last_used_at` so the owner knows when the old key is unused.
- **Tests:**
  - every scope allowed and denied;
  - cross-tenant key gets 404;
  - revoked and expired keys;
  - throttle;
  - the schema exports cleanly.

**As built (2026-12-17):**

- **App** `backend/apps/public_api/`: model `ApiKey`, services, `ApiKeyAuthentication`,
  `HasScope`, a per-key throttle, the public views and the admin key management views. Module
  `public_api` is off by default; every public and admin endpoint returns 404 while it is off.
- **Changes from the plan:**
  - **Served on the store's own domains**, not a shared API host. The key is looked up under the
    host's tenant, so a key used on another store's domain gets 401 (the plan said 404; 401 is
    what an unknown key gets, so a key never reveals that it exists elsewhere).
  - **Key format** `ck_<10 characters>_<secret>`. There is no `live` part, because there are no
    test keys. Lists show the `ck_<10>` prefix.
  - **A key acts as the staff member who created it.** Each call needs the key's scope AND the
    creator's current RBAC permission. A creator can only grant scopes they hold. If the creator
    is disabled or leaves the store, the key stops working (401).
  - **Orders:** status updates only to processing, packed, out for delivery and delivered.
    Cancel, refund and payment changes are not in the API.
  - **New permission** `customers.customer.view` (the customers scope needed one).
  - **Docs** at `/api/public/docs` (schema at `/api/public/schema`) on a store domain while the
    module is on. `web/packages/api-client/openapi/public.yaml` is exported with the others; no
    TypeScript client is generated for it, since the API is for outside systems.
  - Key expiry is optional, from 1 to 730 days. A store can have at most 20 active keys.
  - The rate limit can be configured with `THROTTLE_PUBLIC_API` (default `120/min`).
- **Admin:** Settings → API keys (`public_api.key.manage_settings`). It lists keys with scopes,
  creator, last use, expiry and status; creates a key and shows it once with the API address and
  docs link; and revokes keys.
- **Tests:** `backend/tests/test_phase13_public_api.py` (5): module gate and key management;
  authentication and every scope; orders, stock and customers; a key from another store, revoked,
  expired and disabled-creator keys; and the throttle. The e2e test creates a key in the admin and
  uses it from a separate HTTP client (403 without a scope, 401 after revoking).

## 4. Courier interface and Shiprocket driver (module `couriers`)

- **`apps/integrations/couriers/base.py` interface:**
  - `serviceability(pickup_pin, drop_pin, weight_g, cod, value)` returns a list of `CourierRate`
    (courier name, code, charge, cod charge, estimated days);
  - `create_shipment(shipment, package, pickup)` returns a provider shipment id, an AWB and the
    courier name;
  - `schedule_pickup(...)`;
  - `label(...)` returns a PDF URL or bytes;
  - `track(awb)` returns a list of `TrackingEvent` (time, location, provider status code, text);
  - `cancel(awb)`;
  - `ndr_action(awb, action)` (`reattempt` or `return`);
  - `parse_webhook(request)`.
- **Status mapping:** a per-driver table maps provider status codes to our statuses. Unknown codes
  are kept as provider text and do not change our status.
- **Shiprocket** (`apiv2.shiprocket.in/v1/external`):
  - Login is email and password of an API user, which returns a token. The token is cached,
    encrypted, until shortly before it expires.
  - Endpoints: courier serviceability, adhoc order create, AWB assign, pickup generate, label
    generate, track by AWB, cancel, and NDR list and action.
  - Webhook: the store sets the callback URL in the Shiprocket panel. We verify the token header.
- **Package details:**
  - Product weight and dimensions are used when present. New optional product fields
    `weight_g`, `length_cm`, `width_cm` and `height_cm` are added if they are not there yet.
  - Otherwise the account's default package size is used.
- **Pickup address:** account setting, chosen from the store's locations, or the seller's location
  for seller accounts.
- **Tests:** request building, response parsing and status mapping against fixtures copied from
  the documentation examples; token caching; error handling (401 re-login, 422 validation messages
  shown to staff).
- **Start of step:** re-read the current official API docs, and record the endpoint list and doc
  links in this plan's "As built" notes.

**As built (2026-12-17):**

- **Docs read:** https://apidocs.shiprocket.in (the official Postman collection behind it,
  `documenter.gw.postman.com/api/collections/8407119/SzYW1zB2`), read 2026-12-17. The response
  examples used by the tests are copied from it into `backend/tests/fixtures/shiprocket/`.
- **Endpoints used** (base `https://apiv2.shiprocket.in/v1/external`):
  - `POST auth/login`: the API user's email and password; the token lasts 240 hours. It is cached
    encrypted with the keys and renewed a day before it expires, or after any 401 (once).
  - `GET settings/company/pickup`, `GET account/details/wallet-balance` (connection test).
  - `GET courier/serviceability/` (rates).
  - `POST orders/create/adhoc`, then `POST courier/assign/awb`. If no courier can be assigned, the
    half-made Shiprocket order is cancelled with `POST orders/cancel`.
  - `POST courier/generate/pickup`, `POST courier/generate/label`, `GET courier/track/awb/{awb}`.
  - `POST orders/cancel/shipment/awbs` (before "out for pickup"), `POST ndr/{awb}/action`
    (`re-attempt` or `return`).
  - Tracking webhook: a JSON POST with the store's token in `x-api-key`. Shiprocket asks that the
    URL does not contain "shiprocket", "kartrocket", "sr" or "kr".
- **Code:** `apps/integrations/couriers/`:
  - `base.py`: the interface (`CourierDriver`) and its values: `Parcel`, `Address`, `Item`,
    `BookingRequest`, `CourierRate`, `Booking`, `TrackingEvent`, `Tracking`, `CourierError`, and
    our courier statuses;
  - `shiprocket.py`: the driver, its status table (every documented id, each mapped or left
    unmapped on purpose), and its `ProviderDef`;
  - `services.py`: `parcel_for` (product weights and sizes, else the account's default box) and
    `check_rates`.
- **Changes from the plan:**
  - **Pickup address:** Shiprocket only books from pickup locations registered in Shiprocket, so
    the setting is that location's nickname, not one of our store locations. The connection test
    checks that the nickname exists and caches its PIN code for rates.
  - **No test mode:** Shiprocket has no sandbox, so the account has `live` only, and the setup
    notes say that booking charges the Shiprocket wallet.
  - **Packed size:** the dimensions are on the variant (`length_cm`, `width_cm`, `height_cm`,
    whole centimetres), next to the existing `weight_grams`. They are in the admin product
    editor, the CSV import and export, and the public API. The seller app sends them back
    unchanged.
  - **New "Check rates" action** (`POST …/integrations/accounts/<id>/rates`, store and seller)
    and a panel on a courier account once its test passes. It is free and books nothing.
  - **The tracking webhook receiver moves to step 6**, with the shipment fields it updates, so
    the admin never shows a callback URL that does nothing yet. The driver's `parse_webhook` is
    built and tested now.
- **Module** `couriers` (off by default). Its description says booking from orders is still to
  come; step 6 updates it.
- **Tests:** `backend/tests/test_phase13_couriers.py` (7):
  - module gate and connection test (sign in, pickup lookup, wallet, token cached encrypted, clear
    messages for a wrong pickup name and a wrong API user);
  - rates (query built from the cached PIN and default parcel, Shiprocket's 422 message shown,
    re-login on 401, unreachable gives 502);
  - sellers' own accounts only;
  - booking, pickup, label, tracking, cancel and NDR against the documented responses, and the
    clean-up when no courier is assigned;
  - webhook parsing and the status table;
  - parcel sizing;
  - variant sizes.

  E2E: Shiprocket is offered once the module is on; it is saved without testing, the password
  is never returned, and the product editor saves a packed size.
- **Status:** built to the published API, not yet verified with live keys.

## 5. Delhivery driver

- **API:** `track.delhivery.com` (live) or the documented staging host (test). The header is
  `Authorization: Token <api token>`.
- **Endpoints:**
  - pincode serviceability;
  - shipping charge calculation;
  - waybill fetch;
  - shipment create (`cmu/create.json`, form-encoded `format=json&data=`);
  - pickup request;
  - packing slip (label);
  - tracking by waybill;
  - cancel (edit with cancellation);
  - NDR update.
- **Settings:** the registered pickup location name (the Delhivery "warehouse" name) is an account
  setting.
- **Webhooks:** Delhivery sets push webhooks up through their team. The account page shows our
  callback URL and token to send them, and polling covers stores without a push webhook.
- **Tests:** the same kinds as step 4.

**As built (2026-12-17):**

- **Docs read:** Delhivery's public API reference, https://delhivery-express-api-doc.readme.io
  ("Last-Mile API Integration Document"; its OpenAPI blocks hold the examples), read 2026-12-17.
  The newer Delhivery One developer portal (`ucp.delhivery.com/developer-portal`) needs a
  Delhivery login, so it was not read. The documented examples used by the tests are copied into
  `backend/tests/fixtures/delhivery/`.
- **Hosts and auth:** test mode uses `https://staging-express.delhivery.com`, live mode uses
  `https://track.delhivery.com`. Every call sends `Authorization: Token <token>`. The token
  never expires, so nothing is cached. Tracking also sends the documented `token` query
  parameter; query strings are never logged.
- **Endpoints used:**
  - `GET /c/api/pin-codes/json/?filter_codes=`: serviceability. It is also the connection test,
    which checks that Delhivery collects from the pickup PIN code.
  - `GET /api/kinko/v1/invoice/charges/.json` (`md` S or E, `cgm` grams, `o_pin`, `d_pin`,
    `ss=Delivered`): one rate per service. Each rate is `total_amount`, tax included, plus
    `charge_COD`.
  - `POST /api/cmu/create.json`: form body `format=json&data=<json>`. Delhivery assigns the
    waybill. `& # % ; \` are removed from text, as the reference asks.
  - `POST /fm/request/new/`: pickup request.
  - `GET /api/p/packing_slip`: label.
  - `GET /api/v1/packages/json/?waybill=`: tracking.
  - `POST /api/p/edit` with `"cancellation": "true"`: cancel.
  - `POST /api/p/update` with `act: RE-ATTEMPT`: NDR re-attempt.
- **Status mapping:** pairs of (StatusType, Status) from the reference's lifecycle tables:
  - UD Manifested, Not Picked, Open or Scheduled → pending pickup;
  - UD In Transit or Pending → in transit;
  - UD Dispatched → out for delivery;
  - DL Delivered → delivered;
  - RT anything → RTO in transit;
  - DL RTO → RTO delivered.

  "Pending" counts as a failed delivery only with one of the NDR API's documented NSL codes
  (EOD-74, EOD-15, ST-108…). Reverse-pickup and lost statuses are left unmapped.
- **Settings:**
  - pickup location name (the Delhivery warehouse, case-sensitive);
  - pickup PIN code;
  - service: Surface, Express or both;
  - pickup time (HH:MM India time, 14:00 by default);
  - optional GSTIN;
  - the default box.
- **Changes from the plan:**
  - **Pickup PIN is a setting.** The public API has no way to list a client's warehouses. The
    PIN is needed for rates, and the connection test checks it. Delhivery itself checks the
    warehouse name on the first booking (its error is shown as is).
  - **Rates are Surface and/or Express, from the account's service setting.** The charges API
    gives no delivery estimate, so none is shown. Rates use the parcel's actual weight
    (`cgm`), the only weight input the API documents. A PIN not served for prepaid, or for
    COD on a COD check, gives no rates.
  - **Label:**
    - The reference documents the packing slip as JSON only, for the client to lay out.
    - The driver asks for a PDF (`pdf=true`) and uses an HTTPS `pdf_download_link` if one
      comes back. That parameter is not in the public reference.
    - Otherwise staff are told to print the label in Delhivery One, with the waybill. We do
      not draw Delhivery labels ourselves, because Delhivery must approve a custom label.
    - Check this with live keys.
  - **NDR "return":** the NDR API has no return action. Cancelling a forward parcel turns it
    into a return (the reference's cancel notes), so "return" cancels.
  - **Pickup requests:** the day is the given date, or today if the slot is still 2 hours
    away, otherwise tomorrow. Delhivery allows one open pickup request per warehouse at a time.
    Step 6 treats a refused pickup request as a message to staff, not as a failed booking.
  - **Webhook receiver:** as with Shiprocket, it moves to step 6. `parse_webhook` reads the
    documented push payload (`Shipment.Status`, `NSLCode`, `AWB`).
- **Code:** `apps/integrations/couriers/delhivery.py` (driver, status table, `ProviderDef`). The
  couriers module description now names both providers.
- **Tests:** `backend/tests/test_phase13_delhivery.py` (6):
  - module gate; test and live hosts; token check, with clear messages for a refused token, an
    unserved PIN and bad settings;
  - Surface and Express rates, with no rates for unserved or non-COD PINs and Delhivery's error
    text shown;
  - sellers' own accounts;
  - booking payload, refusals, pickup, label fallback, tracking, cancel and NDR, against the
    documented examples;
  - pickup-day rule;
  - webhook parsing and the status table.

  E2E: Delhivery is offered with test and live modes, and a test-mode account is saved without
  testing. The made-up token never reaches Delhivery and is never shown back.

  The API-key e2e now calls the store's dev host through 127.0.0.1 with its Host header, because
  Node no longer resolves `*.localhost` on this machine.
- **Status:** built to the published API, not yet verified with live keys.

## 6. Couriers in fulfilment

- **Shipment fields:**
  - `courier_account`;
  - `provider` and `provider_shipment_id`;
  - `awb` (stored in `tracking_number`, as today);
  - `courier_name`;
  - `label_url`;
  - `pickup_scheduled_for`;
  - `provider_status` and `last_tracked_at`.
- **New shipment statuses:** `pending_pickup`, `in_transit`, `delivery_failed` (NDR),
  `rto_in_transit` and `rto_delivered`. These sit alongside today's `shipped`,
  `out_for_delivery` and `delivered`.
- **Order events:** every tracking update is stored as `ShipmentEvent` and shown on the order
  timeline and the customer's tracking page.
- **Admin order page:** "Ship with courier":
  - choose the account;
  - see live rates for the package;
  - pick a courier;
  - book;
  - schedule pickup;
  - print the label.

  Cancel before pickup. Manual shipment stays available.
- **NDR / RTO:**
  - A "Delivery problems" list in Orders shows each failed attempt with the courier's reason.
  - Actions: reattempt, or return to origin.
  - When the parcel is back (`rto_delivered`), staff can restock it through the existing returns
    flow.
- **Rates at checkout (optional store setting, default off):**
  - When it is on, checkout shows the cheapest rate, or the fastest per the store's choice, from
    the store's default courier account. A store margin and a "free above" threshold still apply.
  - When the courier API fails, checkout falls back to the existing flat shipping fee, so checkout
    never breaks.
- **Marketplace:** seller dispatch can book through the seller's own courier account, or through
  the store's account if the store allows it (setting `sellers_may_use_store_courier`).
- **Beat task:** `track_open_shipments` runs every 2 hours for courier shipments that are not
  final.
- **Tests:**
  - booking flow with a mocked driver;
  - fallback at checkout;
  - status transitions and the delivered hook (marketplace payout eligibility);
  - RTO restock;
  - isolation.

**As built (2026-12-17):**

Status: built to the published Shiprocket and Delhivery APIs and tested against their documented
responses. **Not yet verified with live keys**; no parcel has been booked with a real account.

- **Models.**
  - `Shipment` gained:
    - `courier_account` (PROTECT, so an account with shipments cannot be deleted);
    - `provider`, `provider_shipment_id`, `provider_order_id`, `courier_code`;
    - `courier_charge` and `cod_amount`;
    - `label_url`, `pickup_scheduled_for` and `pickup_location`;
    - `provider_status`, `last_tracked_at`, `cancelled_at` and `rto_received_at`.
  - Shipment statuses: `pending_pickup`, `in_transit`, `delivery_failed`, `rto_in_transit`,
    `rto_delivered` and `cancelled`, alongside `shipped`, `out_for_delivery` and `delivered`.
  - New `ShipmentEvent` table holds the courier's scans, de-duplicated by a hash of time, code,
    text and location. Staff actions on a parcel are stored there too, marked staff-only.
  - New `CourierSettings` per store:
    - default account;
    - rates at checkout (off by default);
    - cheapest or fastest;
    - margin;
    - whether sellers may use the store's account.
  - `Seller` gained `courier_pickup_location` and `courier_pickup_postcode`.
  - Every new table has RLS and same-tenant triggers.
- **Booking** (`apps/orders/courier.py`) runs in three steps, so no courier call holds the order lock:
  1. plan the parcel under the lock;
  2. call the courier;
  3. record the shipment under the lock.

  If recording fails, the booking is cancelled at the courier. After booking, a pickup is requested
  unless the courier already scheduled one (Shiprocket does this with the AWB) or staff unticked it.
  Each booking uses the shipment number as its reference (S1, S2…), because Shiprocket refuses a
  reused one.
- **Cash on delivery.**
  - The parcel carries what the customer owes for its lines.
  - The parcel that completes the order carries the balance due minus what earlier COD parcels
    collect, so shipping is included.
  - Prepaid orders collect nothing.
  - Shiprocket receives the difference between parcel value and item total as `shipping_charges`
    or `total_discount`.
- **Tracking.**
  - Push: a public receiver at `/api/v1/store/courier-updates` on the store's domain. It is
    authenticated by each courier account's own token in `x-api-key`, compared in constant time,
    and has its own throttle and a 256 KB limit. The path names no courier, because Shiprocket
    refuses URLs containing "shiprocket", "sr" or "kr".
  - Poll: the beat task `track_courier_shipments` runs every 2 hours at :20 for parcels not
    updated in 90 minutes. Staff can also press "Refresh tracking".
  - Parcels it does not know are acknowledged and ignored.
  - Final statuses (delivered, cancelled, returned to the store) never change again.
  - "Delivered" and "out for delivery" go through the same `update_shipment` path as manual
    shipments, so COD collection, order status and the marketplace delivered hook behave the same.
  - Customers see the courier's scans on their order page; staff notes are never shown. No courier
    tracking URL is invented.
- **Admin.**
  - The order page offers "Ship with a courier" when the store has an active courier account:
    1. choose the account, quantities and size;
    2. get rates and choose one;
    3. book, optionally asking for a pickup.

    "Enter a shipment by hand" stays available.
  - Each shipment shows its courier and charge, COD amount and pickup, with these actions:
    - courier label (fetched once, then cached);
    - refresh tracking;
    - request pickup;
    - cancel the booking (only before pickup: the items go back to packed and can be rebooked);
    - deliver again or return to store (after a failed delivery);
    - received back, with or without restock.
  - Orders → "Delivery problems" lists failed deliveries and parcels coming back or returned that
    have not been received yet.
  - Integrations shows a "Courier settings" card with the update address, and each store courier
    account's update token behind "Show".
  - Sellers (expanded) shows and sets a seller's pickup location in the store's courier account.
- **Deviation:** a returned parcel is restocked with a dedicated "received back" action, not the
  customer returns flow. There is no customer return request to attach it to. When everything
  came back, the order becomes `returned`.
- **Rates at checkout.**
  - Shipping zones apply first.
  - If no zone matches and the setting is on, the default account's cheapest or fastest rate plus
    the margin is used.
  - "Free above" still applies.
  - The courier gets at most 5 seconds. Results are cached for 30 minutes, or 5 minutes after a
    failure.
  - On any failure the flat fee is charged.
- **Marketplace (seller API).**
  - New endpoints: `courier-options`, `courier-rates`, `courier` (book), `courier-cancel` and
    `courier-label` on seller orders.
  - A seller books with their own account. They can also use `"store"` when the store allows it
    and has set the seller's pickup location; the booking then uses that pickup location and PIN.
  - Booking marks the seller order dispatched; cancelling puts it back to packed.
  - The seller app screens are step 7.
- **Tests.**
  - `tests/test_phase13_fulfilment.py` (7 tests) covers:
    - Shiprocket booking for a COD order (amount, payload, rates, label caching);
    - push updates (wrong token, unknown parcel, repeats), polling to delivered, sticky final
      status, the customer view;
    - a refused booking (nothing recorded), cancel and rebook as S2, no cancel after collection;
    - a Delhivery failed delivery, reattempt, return, RTO and received back with restock;
    - checkout rate with margin, the 5 s limit, fallback, free threshold, setting off;
    - a seller with the store account and with their own;
    - the beat task and isolation;
    - cheapest and fastest choice.
  - Admin unit tests: `courier-model.test.ts`.
  - E2E (phase13 step 6): courier settings (checkout rates refused without a default account), the
    update address, the account token, and the store receiver refusing a wrong token and ignoring
    an unknown parcel. The e2e does not book a parcel, because that would call a courier with
    made-up keys.

## 7. Seller app: courier

- **Settings:**
  - Courier accounts: add Shiprocket or Delhivery keys, test, enable.
  - The form fields come from the provider registry, shared with the admin.
- **Dispatch:**
  - Choose "manual" (today's flow) or a courier account.
  - Show rates, book, and open or share the label PDF.
  - Shipment status and tracking events appear on the order.
- **Tests:** widget tests with mocked repositories.

**As built (2026-12-17):**

Status: built against the seller API from steps 1 and 6 and covered by widget tests with a fake
API. **Not yet verified with live courier keys or on a device.**

- **Courier accounts.**
  - The app bar has a truck icon, shown when the store has the Couriers module.
  - It opens "Courier accounts": the seller's own accounts with their state, plus "Connect
    Shiprocket" and "Connect Delhivery".
  - The form is built from the server's provider registry, the same one the admin uses:
    - fields are text, email, number, choice or switch;
    - secrets are hidden and never shown back;
    - setup notes are listed.
  - Saving sends only what changed and never an empty secret, mirroring the admin form's logic.
  - The account can be enabled only after "Test connection" passes. Disable and delete are
    available.
- **Dispatch.**
  - When the seller has a courier option, "Dispatch" offers "Book a courier" or "Enter tracking by
    hand" (today's flow). Without options it goes straight to the manual sheet, as before.
  - The booking sheet:
    1. choose the account (their own, or "Store account" when the store shares it);
    2. optional weight and size;
    3. "Get rates", then choose a rate;
    4. choose whether to ask for a pickup;
    5. "Book courier".
  - The sheet shows "courier collects ₹…" for cash on delivery. When the store has not set the
    seller's pickup location yet, the store account shows the store's note and cannot be used.
- **On the order.**
  - The shipment card shows the courier's status, the amount it collects, the pickup time and the
    latest scans.
  - "Courier label" opens the courier's PDF outside the app (`url_launcher`), to print or share.
  - "Cancel booking" is shown while the parcel awaits pickup.
- **Backend fix found here.** With the store's Shiprocket account, a seller's rates used to look
  up the pickup PIN by location name in the store's Shiprocket account. That failed when the name
  was not one of the store's own locations. The PIN the store entered for the seller is now used
  as given. The backend seller test now also covers rates and the label.
- **Tests.** `apps/seller_app/test/courier_test.dart` has 5 tests:
  - connecting an account (required fields, save, test, enable);
  - only changed fields sent;
  - courier dispatch (rates, booking body, tracking card, label, cancel);
  - the store account before its pickup is set;
  - manual dispatch without accounts.

## 8. WhatsApp Cloud API (module `whatsapp`)

- **Account credentials:**
  - phone number id and WhatsApp Business Account id;
  - a permanent access token (system user);
  - the app secret, for webhook signatures;
  - a verify token, which we generate.

  Calls go to `graph.facebook.com/<pinned version>/<phone-number-id>/messages`.
- **Templates:**
  - Business-initiated messages must use templates approved by Meta.
  - Per event, the store maps a template name, a language and the order of body parameters
    (from a fixed list: customer name, order number, amount, courier, AWB, tracking link,
    store name).
  - The admin can fetch the account's approved templates to pick from (message templates
    endpoint).
- **Events:** order confirmed, shipped (with tracking), out for delivery, delivered, delivery
  failed, refund issued. Each event can be switched on separately.
- **Consent:**
  - A WhatsApp opt-in checkbox at checkout and in the account (unticked by default). The consent
    time and source are stored on the customer.
  - Opt-out comes from the account page or from an inbound "STOP" message, received by the
    webhook.
  - Messages are only sent to opted-in customers with a valid phone number (normalised to E.164).
- **Message log:**
  - `WhatsAppMessage` records customer, order, event, template, provider message id and status
    (`sent`, `delivered`, `read`, `failed`, with the error).
  - Statuses come from the webhook.
- **Webhook:**
  - The GET verification handshake (`hub.challenge`).
  - POST is verified with `X-Hub-Signature-256` using the app secret.
- **Sending:** through Celery with retries on 5xx and rate limits. It never blocks the order flow.
- **Tests:**
  - payload building per template;
  - consent gating;
  - signature verification;
  - status updates;
  - STOP opt-out;
  - isolation.

**As built (2026-12-18):**

- **Status:** built to Meta's published Cloud API docs, off by default, **not yet verified with
  live keys** (no WhatsApp Business account yet). E2E never calls Meta.
- **App `apps.whatsapp`** (module `whatsapp`, provider `whatsapp_cloud`, kind `messaging`):
  - Graph API version pinned to `v27.0` in `driver.py`.
  - "Test connection" reads the phone number (display number, verified name, quality rating).
  - "Load approved templates" lists `APPROVED` templates only and counts their `{{n}}` body
    placeholders.
  - Sending is a template message to `+<E.164 digits>`, with body parameters in the order the
    store mapped.
- **Models:**
  - `WhatsAppSettings` (one per store): the account to send from, per-event template, language
    and values, and "offer at checkout".
  - `WhatsAppConsent`: keyed by phone number, not stored on the customer as the plan said,
    because guests can opt in too. It keeps the source (checkout, account, reply) and the
    opt-in and opt-out times.
  - `WhatsAppMessage`: a unique key per event (for example `shipped:<shipment>`), so an event
    never sends twice.
  - All three use tenant RLS, with same-tenant triggers on the account and order links.
- **Gating:** a message is queued only when all of these hold:
  - the module is on;
  - the event is on and has a template;
  - the chosen account is enabled;
  - the phone has opted in.

  When a mapped value is empty (for example no AWB), a `failed` row "Nothing to send for …"
  is logged instead of sending a broken message.
- **Tracking link:** customers get `/account/orders/<n>` on the store's verified domain.
  Guests get the store's home URL, because their order link carries a private key that should
  not go to a third party.
- **Sending** goes through Celery `send_whatsapp`, after the order transaction commits:
  - Retries (4, with backoff) on Meta's rate-limit and temporary codes (4, 80007, 130429,
    131056) and on 5xx/network errors.
  - A rejected token (190) marks the account "needs attention" and fails the message.
  - Statuses only move forward (accepted → sent → delivered → read). `failed` keeps Meta's
    error title and code.
- **Webhook** `/api/v1/store/whatsapp-webhook` on the store's domain:
  - The GET handshake echoes `hub.challenge` only for the account's verify token (its
    callback token).
  - POST is matched to the account by `metadata.phone_number_id` and checked against
    `X-Hub-Signature-256` with that account's app secret. The check assumes Meta's standard
    `sha256=` + HMAC-SHA256 of the raw body; the docs page did not spell out the formula.
  - A wrong signature returns 401 and is still logged.
  - An inbound STOP (also "unsubscribe", "stop all" and similar) turns consent off.
- **Admin:**
  - Integrations shows a "WhatsApp order updates" card: account, offer at checkout, event
    table with template picker and value mapping, callback URL, and the verify token behind
    "Show". It also lists recent messages.
  - The order page shows that order's WhatsApp messages (permission `whatsapp.message.view`).
- **Storefront:**
  - When the store offers it, checkout has an unticked "Send me updates about this order on
    WhatsApp" checkbox.
  - The account page has an on/off card with the number. Changing the number switches the old
    one off.
- **Not done in this step:** the opt-in in the customer Flutter app (web only for now), and
  free-form replies or a shared inbox (out of scope).
- **Tests:**
  - `tests/test_phase13_whatsapp.py` (9) against documented payloads in
    `tests/fixtures/whatsapp/`.
  - Admin `whatsapp-model.test.ts` (5).
  - `phase13.spec.ts` step 8: settings saved, verify token, handshake 403/200, and an unsigned
    POST gets 401.

## 9. RazorpayX automatic seller payouts (inside `multivendor`)

- **Account:** RazorpayX key id and secret, the RazorpayX account number to pay from, and the
  webhook secret. It is a store account only.
- **Seller payout details:**
  - Sellers add a bank account (holder, account number, IFSC) or a UPI id in the seller app. The
    details are stored encrypted, and their display is masked.
  - On first use, a RazorpayX Contact and Fund Account are created, and their ids are stored.
- **Payout model gains:**
  - `method` (`manual` / `razorpayx`);
  - `status` (`proposed`, `approved`, `processing`, `processed`, `reversed`, `failed`,
    `cancelled`);
  - `mode` (IMPS / NEFT / UPI);
  - `provider_payout_id`;
  - `idempotency_key`;
  - `failure_reason`;
  - `approved_by` and `approved_at`.

  Existing payouts stay `manual` / `processed`.
- **Flow:**
  1. "Propose payouts" builds proposals from seller balances, above a minimum.
  2. Staff with `marketplace.payout.approve` approve them, singly or in bulk.
  3. A Celery task calls the payouts API with `X-Payout-Idempotency`.
  4. Webhooks (`payout.processed`, `reversed`, `failed` and others) and polling update the status.

  A reversed or failed payout returns its amount to the seller's available balance. Balance
  counts proposed, approved and processing payouts as committed.
- **Manual payouts:** recording stays available as a fallback.
- **Tests:**
  - balance with in-flight payouts;
  - an idempotent retry does not pay twice;
  - webhook signature and status mapping;
  - reversal restores the balance;
  - approval permission;
  - isolation.

**As built (2026-12-18):**

- **Status:** built to Razorpay's published RazorpayX API docs (read 2026-12-18), off by
  default, **not yet verified with live keys** (no RazorpayX account yet). E2E never calls
  RazorpayX.
- **Provider `razorpayx`** (kind `payouts`, module `multivendor`, store accounts only):
  - Fields: key id, key secret and webhook secret (credentials); the RazorpayX account number
    (setting).
  - "Test connection" is a free read, `GET /v1/payouts?account_number=…&count=1`, with Basic
    auth. It also checks the account number.
  - The setup notes say RazorpayX only accepts calls from allow-listed IPs: the server IP must
    be added in RazorpayX before going live.
- **Seller payout details:**
  - Sellers already gave bank details (encrypted) when applying. The seller app adds a choice
    between that bank account and a **UPI id** (`PUT /api/v1/seller/payout-details`).
  - Changing the bank needs the account number again. The full number is never returned.
  - The seller is always emailed about a change.
  - Changes are refused while a payout is approved or being paid.
  - The RazorpayX contact and fund account are created on the first payout. A hash of the
    details means new details get a new fund account.
- **Model:** `Payout` gains:
  - method, status, mode, account, fund account id, provider id and status;
  - an idempotency key (unique per store);
  - failure reason, attempts, approved by/at, sent/processed at.

  Existing payouts stay `manual` / `processed`. Ledger entries now link to their payout.
- **Money:**
  - Proposing a payout writes the `-amount` ledger entry at once, so `available` already
    excludes it. `balance()` adds `in_payout`, and `paid_out` counts finished payouts only.
  - Cancelled, failed or reversed payouts get one `+amount` entry, written under the payout's
    row lock, so the money returns once.
- **Flow (admin Marketplace → Payouts):**
  - Payout settings: account, minimum (₹500 default) and IMPS/NEFT. UPI ids always use `UPI`.
  - "Propose payouts" (`marketplace.payout.create`) proposes each approved seller's whole
    available balance when it is at least the minimum and the seller has no payout in progress.
  - Staff with the new `marketplace.payout.approve` permission approve one or many.
  - The Celery task `send_payout` creates the payout with `X-Payout-Idempotency`.
  - The table warns when a seller changed details after a payout was proposed.
- **Never paying twice:**
  - The key is fixed when the payout is proposed. The fund account, amount, mode and
    reference (our payout id) are fixed at the first attempt, so retries send the same key
    and body.
  - Network errors and 5xx/429 are retried 5 times (1–16 min).
  - After the last attempt the payout stays `approved` with a note. **Retry** resends it, and
    **Cancel** is refused, because RazorpayX may already have it.
  - 4xx answers mean nothing was created: the payout fails and the money returns. A 401 also
    flags the account.
- **Status:**
  - queued, pending and scheduled → processing; rejected → failed.
  - processed records the UTR as the reference and notifies the seller.
  - reversed, failed and cancelled return the money and notify the seller.
  - Final statuses never change.
  - Updates come from the webhook `/api/v1/store/razorpayx-webhook` on the store's domain:
    `X-Razorpay-Signature`, hex HMAC-SHA256 of the raw body. A wrong signature gets 401 and
    is logged.
  - Matching is by RazorpayX id, else by our reference, and the amount must match.
  - Hourly polling (`poll_razorpayx_payouts`) checks payouts still processing after 30 minutes.
  - Staff also have "Check status".
- **Assumed from the docs:**
  - `mode: "UPI"` for VPA fund accounts. The create-payout page lists only NEFT/RTGS/IMPS, but
    Razorpay's webhook sample shows a UPI payout.
  - The signature is a hex digest. The docs label it "HMAC Hex Digest".
- **Seller app:** a Payout details screen (bank or UPI) from Earnings; a "Being paid out"
  amount; payout status and UTR in the payouts list.
- **Tests:**
  - `tests/test_phase13_payouts.py` (7) against documented payloads in
    `tests/fixtures/razorpayx/`.
  - Admin `payouts-model.test.ts` (5).
  - Seller app `payouts_test.dart` (5).
  - `phase13.spec.ts` step 9: account saved, payout settings, no proposing while the account
    is not enabled, and a wrong webhook signature gets 401.

## 10. Razorpay go-live and reconciliation

- **Live checklist:** a Payments settings panel that shows:
  - the key mode, detected from the `rzp_live_` / `rzp_test_` prefix;
  - whether the webhook secret is set;
  - the last webhook received;
  - whether a successful live payment has been seen.
- **Webhook setup guide:** `docs/integrations/razorpay.md`, covering the URL to enter, the events
  to select and how to test.
- **Settlement reconciliation:**
  - A daily beat task, plus "Fetch now" for a date range, reads Razorpay's settlement recon
    endpoint with the store's keys.
  - The results are stored as `SettlementItem`: settlement id, payment or refund id, amount, fee,
    tax and settled at.
  - Report with CSV export:
    - per settlement: gross, fees, tax and net, with the UTR;
    - paid payments not yet settled after N days;
    - settled items with no matching payment;
    - fee totals per month.
- **Tests:** parsing fixtures, matching, the unmatched lists, isolation.

**As built (2026-12-18):**

- **Status:** settlement fetching is built to Razorpay's published Settlements API (read
  2026-12-18) and **not yet verified with live data**. Razorpay's docs do not say whether test
  keys produce settlement data.
- **Go-live checklist** (Orders → Payments & shipping) has five steps:
  - live keys saved (`rzp_live_` and a secret);
  - Razorpay turned on;
  - webhook secret saved;
  - a signed webhook received (the last event and time are shown);
  - a live payment received.

  Only signed webhooks count. Only a real, non-simulated Razorpay payment taken with live keys
  ticks the last step. The settings API adds `key_mode`, `checklist`, `last_webhook_at`,
  `last_webhook_event`, `live_payment_at` and `webhook_path`.
- **Guide:** `docs/integrations/razorpay.md` covers test mode first, live keys, the webhook URL
  on the store's domain, the events (`payment.captured`, `payment.failed`, `refund.processed`),
  the first live payment, the settlements page and troubleshooting.
- **Reconciliation:**
  - `GET /v1/settlements/recon/combined?year&month&day&count=1000&skip`, one call per day,
    paged. It goes through `integrations.http.send`.
  - Items are upserted as `SettlementItem` (unique Razorpay id per store, RLS, same-tenant
    trigger). Paise become rupees.
  - Payments match `Payment.provider_payment_id`; refunds match `Refund.provider_refund_id`.
  - The daily beat task `fetch_razorpay_settlements` (07:30) fetches the last three days for
    every active store with Razorpay on.
  - "Fetch now" takes up to 31 past days. The last run and error are saved and shown; a fetch
    error is answered without rolling that note back.
- **Report** (Orders → Settlements, new permission `payments.settlement.view`; fetching and
  settings need `payments.settings.manage_settings`):
  - per settlement: UTR, items, gross (payments), refunds, fees, tax, net (credit − debit);
  - paid online payments not settled after N days (3 by default, 1–30). Simulated payments are
    left out;
  - settled payments and refunds with no match here;
  - fees and tax per month.

  Each table downloads as CSV. Cells starting with = + - @ are prefixed with ' unless they are
  numbers.
- **Fixed along the way:** the Payments form's "saved" message was lost when the form
  remounted after saving.
- **Tests:**
  - `tests/test_phase13_settlements.py` (4) against the documented recon example in
    `tests/fixtures/razorpay_settlements/`.
  - Admin `settlements.test.ts` (2).
  - `phase13.spec.ts` step 10: checklist with test keys, the empty settlements report and its
    CSV header. "Fetch now" is not pressed.

## Out of scope (listed as gaps in the report)

- SMS provider (the owner chose WhatsApp only). The messaging interface leaves room for one.
- Courier aggregators other than Shiprocket and Delhivery.
- Automatic seller KYC or bank-account verification (penny drop).
- Public API write access to money (payments and refunds).
- **Live verification:** steps 4–10 are verified with mocked responses. Each needs one sandbox or
  live check when the owner has the account.

## Tests

- **Backend:** every step adds tests as listed above, using mocked HTTP (no network in tests).
  The full suite runs on each step.
- **Web:** form generation from the provider definitions; webhook and API key screens
  (unit tests where there is logic).
- **E2E (Playwright):**
  - an outgoing webhook delivered to a local test receiver, with the signature verified;
  - a public API key used with and without scope;
  - integration account forms (save, secret masked, test-connection error shown);
  - courier booking against a mocked driver, enabled only in the test environment like the
    payments simulator, never in production.
- **Flutter:** seller app courier and payout-details screens; customer app WhatsApp opt-in.
- **Regression at the end:** backend, web, Flutter, and Playwright twice. Then the report and the
  roadmap update.

## Docs

`docs/integrations/` gets one setup guide per provider: where to get each key, which webhook URL to
paste and what "Test connection" checks.
