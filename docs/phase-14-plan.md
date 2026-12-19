# Phase 14 plan: marketing growth

Status: **planned** (2026-12-18). The owner asked for this phase to start. Source:
[roadmap-next.md](roadmap-next.md) § Phase 14.

## Decisions taken for this plan

No provider account is needed in this phase. These choices were made by default, and the owner
can change any of them before the step that uses it.

- **Campaign email goes through the store's own email server.** It uses the store SMTP from
  Phase 11 (Admin → Email settings). The shared platform sender is a Gmail account, with a
  daily limit and a reputation shared by every store, so it is never used for bulk mail. A store
  without its own server can still send test emails to itself.
- **SMS is not built.** The owner chose WhatsApp only in Phase 13, so "SMS / WhatsApp campaigns"
  becomes WhatsApp campaigns through the Phase 13 WhatsApp account.
- **WhatsApp marketing needs its own consent.** Agreeing to order updates is not agreeing to
  offers, so marketing consent is asked for and stored separately. Meta's rules and pricing
  require the same.
- **Points are a discount; gift cards are a payment.**
  - Redeemed points lower the price, like a coupon, so GST is worked out on what the customer
    pays.
  - A gift card pays for the order, like exchange credit (Phase 12). GST is unchanged, refunds go
    back to the card, and buying a gift card is not a taxable sale. Under the GST rules for
    vouchers, tax is charged when the card is spent. This needs the store's accountant to
    confirm, and the report says so.
- **Rewards wait for the return window.**
  - Points for an order are pending until the order is delivered and the store's return window
    has passed.
  - Referral rewards are granted only then, and only for the friend's first such order.
  - A return or refund before that point cancels the pending reward. After it, a refund takes
    back points in proportion, and the balance may not go below zero.

## Principles

- **Off by default.** New modules: `loyalty`, `referrals`, `gift_cards`, `campaigns` and
  `comparison`. A store that turns nothing on sees today's behaviour.
- **Ledgers, never edited balances.**
  - Points and gift card values live in append-only ledgers. The balance is the sum of the
    entries, also kept on the account row.
  - Every change takes the account's row lock (`select_for_update`). A database check keeps the
    balance at zero or more, so two checkouts racing for the same points or card cannot both win.
  - Tests prove this with real concurrent transactions.
- **The server decides money.** Points value, gift card amounts and discounts are worked out on
  the server when the order is placed. The client only says "use my points" or gives a card code.
- **Gift card codes are secrets.**
  - Each code is 16 characters from an unambiguous alphabet. The database stores an HMAC of the
    code (looked up by HMAC) and the last 4 characters.
  - The full code is shown once to staff who issue it, and emailed to the recipient.
  - Balance checks and checkout attempts are rate-limited per IP address and per session, so
    codes cannot be guessed.
- **Consent is recorded.**
  - Every opt-in and opt-out is stored with its channel (email or WhatsApp), source (checkout,
    account, newsletter form, import, reply STOP, unsubscribe link) and time.
  - Campaigns go only to people whose latest record for that channel is an opt-in.
  - The existing newsletter subscribers and marketing opt-outs are migrated into it.
- **Every marketing email can be undone in one click.** An unsubscribe link and the
  `List-Unsubscribe` / `List-Unsubscribe-Post` headers (RFC 8058). The landing page asks for a
  button press, as today, so link scanners cannot unsubscribe people.
- **Tenant isolation everywhere.** Every new model is a `TenantOwnedModel` under RLS with
  same-tenant triggers, and the tests check isolation between stores.
- **No deployment** without the owner's approval.

## Order of work

| Step | Item | Module |
| --- | --- | --- |
| 1 | Loyalty points: settings, ledger, earning, expiry, admin | `loyalty` |
| 2 | Redeeming points at checkout (web and API) | `loyalty` |
| 3 | Gift cards: issuing, ledger, balance check, admin | `gift_cards` |
| 4 | Selling gift cards and paying with them at checkout | `gift_cards` |
| 5 | Referrals: codes, links, rewards after the return window, fraud limits | `referrals` |
| 6 | Marketing consent and customer segments | `campaigns` |
| 7 | Email campaigns: editor, test, schedule, send, unsubscribe, opens and clicks | `campaigns` |
| 8 | WhatsApp campaigns | `campaigns` + `whatsapp` |
| 9 | Product comparison (storefront and app) | `comparison` |
| 10 | Customer app: points, gift cards, referrals, marketing consent | all |

Every step can be verified fully on this machine. A WhatsApp campaign (step 8) is tested
against Meta's documented responses, like Phase 13, and needs a live check with the owner's
WhatsApp account.

## 1. Loyalty points (module `loyalty`)

- **Settings (per store):**
  - points per ₹100 spent;
  - a bonus for the first order;
  - a bonus for signing up (off by default);
  - what one point is worth when redeemed (₹ per point);
  - the minimum points to redeem;
  - the most of an order that points may pay (percent);
  - expiry in months (0 = never).
- **Models:**
  - `LoyaltyAccount`: one per customer, holding the balance and pending points. A check
    constraint keeps the balance ≥ 0.
  - `PointsEntry`, the ledger:
    - kind: earn, bonus, redeem, restore, expire, adjust or reverse;
    - points (signed), order link, a note;
    - for earned points, the date they expire and the part not used yet, so expiry can use them
      up oldest first.
- **Earning:**
  - On delivery the order's points become pending, worked out on what was paid for items
    (excluding shipping, gift card value and points).
  - A beat task makes them available once the return window has passed. Cancelling or
    returning the order before then removes them.
  - A refund after that takes back points in proportion, never below zero; the shortfall is
    noted.
- **Expiry:** a daily beat task expires unused earned points (oldest first). Customers are told
  by email 14 days before, if they have not opted out of marketing.
- **Admin:**
  - Marketing → Loyalty: settings, a customer's balance and history, and manual adjustments
    with a required reason.
  - Customers page: a points column.
  - New permissions: `loyalty.points.view`, `loyalty.points.adjust` and
    `loyalty.settings.manage_settings`.
- **Storefront:** the account page shows the balance, pending points, history and what expires
  next. Product and cart pages show "earn N points".
- **Tests:** earning rules, the pending-to-available move, a return before and after the
  window, expiry order, adjustments, isolation, and **two concurrent adjustments that would take
  the balance below zero (one must fail)**.

**As built (2026-12-18):**

- **App** `apps.loyalty` (module `loyalty`, off by default):
  - Models:
    - `LoyaltySettings` (one per store);
    - `LoyaltyAccount` (balance and pending; database checks keep both at zero or more);
    - `PointsEntry`, the ledger: kind, status `pending` / `posted` / `cancelled`, signed points,
      order link, note, available date, unused part and expiry (for lots), points taken back.
  - Unique rules: one earn entry per order, one first-order bonus and one sign-up bonus per
    customer.
  - RLS on all three, and same-tenant triggers on the customer, account and order links.
- **Lots:** each posted positive entry is a lot with its unused points and expiry. Spending,
  expiry and take-backs use the lot that expires first (lots that never expire last), so the
  balance always equals the sum of the lots. Every change takes the account's row lock.
- **Hooks:**
  - The order timeline helper calls `loyalty.on_order_event`: delivered makes points pending,
    and cancelled drops pending points.
  - `_refund` calls `loyalty.on_refund`, which shrinks pending points or takes back posted ones
    (never below zero; the shortfall is noted on the entry).
  - Points are earned on `(subtotal − discount_total)` × the share of the total still kept after
    cancelled lines and refunds, so shipping never earns.
  - Guests, staff accounts and exchange replacement orders earn nothing.
- **Change from the plan:** the sign-up bonus is given when the customer **verifies their
  email**, not at registration, so throwaway accounts cannot collect it.
- **Beat tasks:**
  - `release_loyalty_points` runs hourly at :10. It posts points whose return window has passed.
    With a 0-day window they are posted at delivery.
  - `expire_loyalty_points` runs daily at 04:10. It expires lots that are past their date, then
    emails customers whose points expire within 14 days, once per lot. Customers who opted out
    of marketing email are skipped.
- **Admin:**
  - Marketing → Loyalty points, a tab shown when the module is on:
    - a rules form with a plain-language explanation of the settings;
    - totals and the customers with points;
    - search for any customer by email, name or phone;
    - a customer's summary, history (pending and cancelled entries are marked) and "Adjust
      points" (a reason is required and shown to the customer).
  - Permissions: `loyalty.points.view`, `loyalty.points.edit` and
    `loyalty.settings.manage_settings`. The RBAC vocabulary has no "adjust", so `edit` is used.
  - There is no Customers page in the admin, so the plan's "points column" is the list on this
    page.
- **API:**
  - Admin: `/api/v1/admin/loyalty/settings`, `/accounts`, `/customer-search`,
    `/customers/<id>` and `/customers/<id>/adjust`.
  - Store: `GET /api/v1/store/loyalty`. It returns the programme, and when signed in the
    customer's points and their last 50 entries. While the module is off it says
    `enabled: false`.
- **Storefront:**
  - "Earn N points once delivered" on the product page and in the cart. This is display only,
    rounded down like the server.
  - A "Your points" card on the account page: to spend, worth, pending, next expiry and the
    last 10 entries.
- **Not yet:** spending points (step 2). The module description and the admin hint for the two
  spending settings said so until step 2.
- **Tests:**
  - `tests/test_phase14_loyalty.py` (8):
    - module gate and settings validation;
    - the return window, with the bonus given once;
    - a refund before and after posting, including the already-spent shortfall;
    - guest orders;
    - adjustments, oldest-lot-first spending, the expiry email once and expiry;
    - the sign-up bonus after verification;
    - isolation;
    - **4 concurrent spends of 40 from 100 points, of which exactly 2 succeed and the lots
      still match the balance**.
  - Admin `loyalty-model.test.ts` (4) and storefront `loyalty.test.ts` (2).
  - `phase14.spec.ts` (4).
- **Guide:** [docs/marketing/loyalty.md](marketing/loyalty.md).

## 2. Redeeming points at checkout

- **Cart:** the cart gets "use points" (on/off). The cart's price shows the points used and the
  discount, worked out on the server. The discount is the whole balance up to the store's
  percent limit, in steps of whole points, and never more than the items' total after coupons.
- **Discount:** spread across the lines like a coupon discount, so GST is worked out on what
  is paid. It is stored on the order as `points_discount` with `points_redeemed`, inside
  `discount_total`, so the existing total checks still hold.
- **Placing the order:**
  - The redeem entry is written in the checkout transaction under the account lock. Too few
    points by then means a clear 409, and the cart is re-priced.
  - Cancelling an unpaid or a cancelled order writes a restore entry, once.
  - A refund gives points back in proportion to the refunded share, as a restore entry.
- **API:** the store API cart and checkout accept `use_points`. Admin manual orders (Phase 12)
  do not redeem points in this phase.
- **Tests:** limit rules, GST split with points, cancel and restore once, refund restore,
  **two checkouts spending the same points at the same time (one gets 409)**, and coupons plus
  points together.

**As built (2026-12-18):**

- **Models** (migration `orders.0015_loyalty_points`):
  - `Cart.use_points`;
  - `Order.points_redeemed` and `Order.points_discount`;
  - `OrderLine.points_discount`.
  Database checks keep the points part inside `discount_total` and each line's discount.
- **Pricing** (`price_cart`): `loyalty.quote` works out what the customer may use on the items
  after the coupon, capped so that at least ₹1 is left to pay (otherwise a ₹0 online payment
  would fail). The value is spread over the lines in proportion to what is left on each, and
  added to each line's `discount_amount`, so GST and earning both use what is paid. The cart
  returns `points` (available, usable, value, minimum, problem, using) and `points_discount`.
- **API:** `PUT /api/v1/store/cart/points {use}` instead of a `use_points` field on checkout.
  The choice is kept on the cart, like the coupon. It returns 403 for guests and 409
  `points_unavailable` when there are none to use. Order details include `points_redeemed` and
  `points_discount`.
- **Checkout:** the cart is priced again inside the checkout transaction, then
  `loyalty.redeem` writes the redeem entry under the account lock. If another order spent the
  points in between, it raises 409 `points_changed` and nothing is placed. The cart's choice is
  cleared when the order is placed.
- **Restores:** cancelling restores all spent points. A refund restores
  `(refunded + cancelled lines) / total` of them, less what was already restored, as a new lot.
  The hooks are the step 1 hooks (the cancelled event and `_refund`).
- **Marketplace:** `OrderLine.seller_total` (= line total − discount + points share) is used for
  the seller's subtotal, commission and returns, so the store bears the points cost. This is
  the plan's decision.
- **Change from the plan:** staff manual orders use customer-less carts, so they never use
  points. The plan already said so.
- **Storefront:**
  - "Use N points (₹X off)" checkbox in the cart and the checkout summary; below the minimum
    the reason is shown instead;
  - a separate "Points" line in the totals and "Points (N)" on the order page.
- **Admin:**
  - the order page now shows the discount (it showed none before) and a "Points (N)" line;
  - the loyalty rules hints describe spending.
- **Tests:**
  - `tests/test_phase14_points_checkout.py` (8):
    - quote, use and place an order, with earning on what was paid;
    - GST on what is left to pay;
    - the minimum and guests;
    - a coupon plus a 100% cap leaving ₹1;
    - cancel and two refunds restoring once;
    - points changed between cart and checkout;
    - marketplace sellers paid before points;
    - **3 concurrent orders of 200 points from 300, of which exactly one succeeds and the lots
      still match the balance**.
  - Storefront `loyalty.test.ts` (+2).
  - `phase14.spec.ts` (+1).

## 3. Gift cards (module `gift_cards`)

- **Models:**
  - `GiftCard`:
    - code HMAC and last 4 characters;
    - initial value, balance (check ≥ 0), currency;
    - expires on;
    - status: active, disabled or expired;
    - recipient name and email, sender name, message;
    - issued by (staff) or bought on an order.
  - `GiftCardEntry`, the ledger: issue, redeem, refund back, adjust, expire.
- **Expiry:** issued cards last 12 months by default (store setting, at least 12 months by
  default to suit Indian voucher practice). A daily task expires them, and the remaining value
  is recorded.
- **Admin (Marketing → Gift cards):**
  - issue a card: amount, recipient, message, send now or on a date. The code is shown once;
  - list cards (last 4 characters, balance, status), disable or enable, adjust with a reason,
    resend the email, view the ledger.
  - New permissions: `gift_cards.card.view`, `gift_cards.card.issue` and
    `gift_cards.card.adjust`.
- **Email:** the recipient gets the code, amount, expiry, message and a link to the store. The
  sender is told when it has been sent.
- **Balance check:** a storefront page checks a code's balance and expiry. It is rate-limited
  (per IP address: 10 per hour) and every failure is logged.
- **Tests:** code format and storage (no plain code in the database), issue, email, disable,
  expiry, rate limit, isolation, and **two concurrent redemptions of the same card that would
  exceed the balance (one fails)**.

**As built (2026-12-18):**

- **App** `apps.gift_cards` (module `gift_cards`, off by default):
  - Models:
    - `GiftCardSettings` (validity in months, 12 to 120, default 12);
    - `GiftCard`: code HMAC, last 4, encrypted code, initial value, balance (database check ≥ 0),
      currency, expiry date, status, recipient, sender (name, and an email for step 4),
      message, send time, sent time, issued by, order (step 4), staff note;
    - `GiftCardEntry`, the ledger: issue, redeem, refund, adjust, expire, with the balance
      after each entry.
  - RLS on all three, and same-tenant triggers on the order and card links.
- **Codes:**
  - 16 characters from `ABCDEFGHJKMNPQRSTUVWXYZ23456789`, shown as 4 groups of 4.
  - Found by HMAC-SHA256 of store id + code, keyed with the new optional `GIFT_CARD_CODE_KEY`
    (`DJANGO_SECRET_KEY` when unset). It can never change; docs/operations.md says so, including
    what to do before rotating the secret key.
  - **Change from the plan:** a scheduled send and "resend the email" both need the code later,
    so it is also stored encrypted with the payment key ring. It is added to
    `rotate_encryption_keys`, so no new production setting is needed. The clear code is never
    stored or logged, and it is decrypted only in the email task.
- **Services:** issue, resend, enable/disable, adjust with a reason, and the step 4 primitives
  `redeem` (needs the caller's transaction; takes the row lock, then re-checks status, expiry and
  balance) and `refund_to` (a refund to an expired card makes it active again for at least a
  month). Every change writes a ledger entry and an audit record.
- **Tasks:** `send_scheduled_gift_cards` every 15 minutes (a date-only send time means 9 am
  that day) and `expire_gift_cards` daily at 04:20, which records the value left. The email task
  `send_gift_card_email` runs after the issue commits. The buyer (`sender_email`) is told once,
  when the card is first sent.
- **Permissions:** `gift_cards.card.view`, `gift_cards.card.create` (issue and resend),
  `gift_cards.card.edit` (disable, enable, adjust) and `gift_cards.settings.manage_settings`.
  The RBAC vocabulary has no "issue" or "adjust", so `create` and `edit` are used, as for
  loyalty.
- **API:**
  - Admin: `/api/v1/admin/gift-cards` (list with totals; issue returns the code once),
    `/<id>`, `/<id>/status`, `/<id>/adjust`, `/<id>/resend` and `/settings`.
  - Store: `POST /api/v1/store/gift-cards/balance` with scope `gift_card_check` (10/hour per
    IP, `THROTTLE_GIFT_CARD_CHECK`; raised in CI and local `.env` for the e2e suite). Unknown
    codes are logged with the IP and without the code. While the module is off it returns 404
    `not_available`.
- **Admin:** Marketing → Gift cards. Issue form; the code panel ("Copy the code now"); list
  with search (code, last 4, recipient) and status filter; card detail with summary,
  disable/enable, resend, adjust and history; rules.
- **Storefront:** `/gift-cards/balance` (linked from the email). It checks the code's shape
  first, then shows the balance, the expiry, or why the card cannot be used.
- **Tests:**
  - `tests/test_phase14_gift_cards.py` (9):
    - module gate and settings;
    - codes random, in the alphabet, and never stored in clear;
    - issue and email, with validation and resend;
    - scheduled send and the buyer told once;
    - disable, adjust and the balance check;
    - expiry recording the value left;
    - rate limit (the 11th check from one IP gets 429) and logging without the code;
    - isolation;
    - **two concurrent ₹300 redemptions from a ₹500 card, of which exactly one succeeds and the
      ledger still matches the balance**.
  - Admin `gift-cards-model.test.ts` (4) and storefront `gift-cards.test.ts` (2).
  - `phase14.spec.ts` (+1).
- **Guide:** [docs/marketing/gift-cards.md](marketing/gift-cards.md).

## 4. Selling gift cards and paying with them

- **Selling:**
  - A "Gift cards" page on the storefront (when the module is on): preset amounts set by the
    store and an optional custom amount within limits, the recipient's name and email, a
    message, and the send date.
  - It creates an order with a gift-card line. This is a system product, created once per store
    when the module is turned on: digital, no shipping, no GST. The order is paid online only,
    since COD and gift cards cannot pay for gift cards.
  - The card is issued and emailed when the order is paid (on the send date, if one was set).
  - The order needs no shipping and becomes delivered once the card is sent.
  - A gift card order is never a GST tax invoice. It gets a receipt, and the GST report leaves it
    out.
  - Refunding an unsent card cancels it. A card that was sent can be refunded only by staff,
    and only its unused balance, which disables the card.
- **Paying:**
  - At checkout the customer enters one or more card codes. The server checks them and takes
    the most it can from each, oldest expiry first.
  - Each card becomes a `Payment` with method `gift_card`, taken in the checkout transaction
    under the card's lock.
  - If the cards cover everything, the order is paid at once. Otherwise the rest is paid online
    or COD, as exchange credit does (Phase 12).
- **Refunds and cancels:** `refund_paid` already refunds across payments, newest first. A gift
  card payment is refunded to its card as a ledger entry, not to the bank.
- **Admin:** the order page shows the cards used (last 4 characters).
- **Tests:** a full-cover and a split payment (online and COD), a cancel restoring the card, a
  partial refund back to the card, an expired or disabled card refused, the GST report leaving
  out gift card sales, paid-then-issued, and a scheduled send.

**As built (2026-12-19):**

- **Models** (migrations `gift_cards.0002_selling_and_paying`, `orders.0016_gift_card_channel`,
  `payments.0008_gift_card_method`):
  - `Order.Channel.GIFT_CARD` ("Gift card sale"), `Order.PaymentMethod.GIFT_CARD` (paid in full
    by cards) and `Payment.Method.GIFT_CARD` (`provider_payment_id` = the card's last 4);
  - `GiftCardSettings`: `sell_online` (off by default), preset amounts (up to 6), another
    amount allowed, and its smallest and largest;
  - `GiftCardEntry.payment`: the payment a redeem made, so its refunds find the card;
  - `CartGiftCard` (cards entered at checkout; the card is remembered, never the code) and
    `GiftCardPurchase` (what the buyer asked for, and the card once issued).
  - RLS and same-tenant triggers on the new tables and the new link.
- **Change from the plan:** no system product. A gift card order is created directly, with one
  line that has no product (`requires_shipping` false, SKU `GIFT-CARD`), so it never shows in
  the catalog, search or stock. It has no GST snapshot, so it gets no invoice number, and the
  GST report (which counts only orders with a GSTIN snapshot) leaves it out. The PDF is titled
  "RECEIPT" with "GST is charged when the card is spent".
- **Selling** (`apps/gift_cards/sales.py`): `POST /api/v1/store/gift-cards/purchase` (signed-in
  customers only; amount checked against the presets or the allowed range; online payment only)
  and `GET /api/v1/store/gift-cards` for the page.
  - `orders._confirm` calls `on_order_paid`, which issues the card once (with the buyer as
    `sender_email`) and emails it now or on the date.
  - The order stays confirmed until `send_email` calls `on_card_sent`, which makes it
    delivered.
  - Cancelling before the send cancels the card (balance to 0, disabled).
  - `manual_refund` on a gift card sale is capped at the card's unused balance, then takes that
    off the card and disables it.
  - Gift card sales earn no loyalty points.
- **Paying:**
  - `POST /api/v1/store/cart/gift-cards {code}` (scope `gift_card_check`, plus 5 wrong codes an
    hour per cart, kept in the cache) and `DELETE /api/v1/store/cart/gift-cards/<id>`.
  - `price_cart` returns `gift_cards` (last 4, balance, what each pays, problem),
    `gift_card_total` and `amount_due`. The earliest expiry pays first, and the total is
    unchanged.
  - Checkout charges each card in its transaction (`gift_cards.pay_order`: a paid `gift_card`
    payment, then `redeem` under the card's lock). A card that stopped working means 409
    `card_unusable`. When the cards cover everything the method becomes `gift_card` and the
    order is paid at once. Otherwise COD collects `amount_due`, and `start_online_payment`
    charges `total − paid_total`.
  - The COD limits apply to the amount due.
  - **Change from the plan:** cards cannot be combined with a deposit (made-to-order items).
    The cart says so and checkout refuses, so instalments and cards never mix.
  - `checkout-options` has `gift_cards`, so the checkout shows the code box only when the
    module is on.
- **Refunds:** `_refund` of a `gift_card` payment calls `gift_cards.refund_payment` (a refund
  entry on the card; a refund to an expired card reactivates it for at least a month) and adds
  the timeline line "put back on gift card ending …". `refund_paid` keeps going newest first,
  so the online part is refunded before the card. A cancel, or an unpaid online order expiring,
  restores the card through the same path.
- **Order detail:** `gift_cards` (last 4, amount, refunded) for customers and staff.
  `amount_to_pay` is the total less what is already paid.
- **Storefront:**
  - `/gift-cards`, the buying page: preset buttons, another amount, recipient, from,
    message, send date, then Razorpay or the simulator;
  - a "Gift cards" footer link while selling is on;
  - the checkout's gift card box with each card's amount, "To pay", and "Paid in full by gift
    card" in place of the payment choices;
  - the cards on the order page.
- **Admin:**
  - rules for selling (sell online, amounts, another amount and its range);
  - "Gift card" payment labels, "gift card sale" in the orders list;
  - the cards in the order totals.
- **Tests:**
  - `tests/test_phase14_gift_card_payments.py` (7):
    - two cards covering an order, earliest expiry first;
    - the rest paid online, then a refund that goes to the online payment first and the card
      second;
    - the rest by COD, and a cancel restoring the card;
    - a partial refund back to the card;
    - unknown, expired and disabled cards refused, a card disabled after it was applied
      refusing checkout, and the per-cart wrong-code limit;
    - buying a card: issued once paid, emailed with the buyer told, delivered, no invoice, no
      points, left out of the GST report;
    - a scheduled card cancelled before sending, and a staff refund of a used card capped at its
      balance and disabling it.
  - Storefront `gift-cards.test.ts` (+1), admin `gift-cards-model.test.ts` (+2) and
    `phase14.spec.ts` (+1).
  - Concurrent redemption is the step 3 test: checkout uses the same `redeem`.

## 5. Referrals (module `referrals`)

- **Codes:** each customer gets a referral code (8 characters) and a link
  `https://<store>/r/<code>`. The link sets a 30-day cookie, and the code can also be typed at
  sign-up.
- **Rewards (store settings):**
  - The friend gets a welcome reward on sign-up: a single-use coupon for their first order (a
    percent or an amount, with a minimum order), or points if loyalty is on.
  - The referrer gets points or a coupon once the friend's first order passes the return window
    (as in step 1).
- **Fraud limits:**
  - No self-referral: the same account, email, phone or shipping address as the referrer is
    refused.
  - One referral per friend, for new customers only (no earlier orders).
  - A cap on rewards per referrer per month (store setting, 10 by default).
  - The friend's order must reach a minimum value.
  - Rewards are reviewed by staff if the store turns that on.
  - Every refusal is recorded with its reason.
- **Admin (Marketing → Referrals):** settings, the referrals list (pending, rewarded, refused
  with reason), top referrers, and manual approve or refuse. New permissions:
  `referrals.referral.view` and `referrals.settings.manage_settings`.
- **Storefront:** the account page shows the code, link and share buttons, plus the person's
  referrals and rewards.
- **Tests:** the link, cookie and sign-up path; the reward only after the window (not on
  delivery); a refused self-referral and same address; the monthly cap; a return cancelling the
  reward; the friend's coupon being single-use; isolation.

**As built (2026-12-19):**

- **Models** (`apps/referrals`, migration `referrals.0001_initial`, RLS and same-tenant
  triggers on every table and link): `ReferralSettings` (one per store), `ReferralCode` (one
  per customer, unique per store, created on first view; 8 characters from the gift card
  alphabet) and `Referral` (one per friend: status pending → qualifying → review → rewarded,
  or refused with a reason; the order, when the reward is due, the coupons or points given and
  who decided).
- **Sign-up:** `RegisterSerializer.referral_code` (optional), else the `ref` cookie; an unknown
  code is ignored. The same email (ignoring Gmail dots and `+tags`) or phone is refused at once.
  `verify_email` calls `on_email_verified`, which gives the friend's reward once.
- **Friend's first order:** the `orders._event` hook on delivered checks: new customer (no
  earlier order that was not cancelled or unpaid, gift card sales aside), the minimum value, and
  the referrer's phone and addresses (saved ones and the shipping addresses of their orders).
  The referral then waits for the return window (`available_at`). A cancel or a refund (the
  `_refund` hook) that takes the order below the minimum refuses it.
- **Change from the plan, minimum value:** counted on items before discounts, less the share
  cancelled or refunded, so a friend who uses their own welcome coupon is not refused for it.
- **Rewards:** hourly task `release_referral_rewards` (minute 25). Past the window it checks the
  monthly cap (under a lock on the referrer's code row, so two rewards cannot both pass) and
  rewards, refuses, or moves to review. Coupons are single-use, `customer_ids` = that customer,
  valid `coupon_days`, code `REF` + 8 characters; the friend's is first-order-only with the
  minimum. Points use the new `loyalty.grant_bonus` (reasons `referred` and `referral`). The
  referrer is emailed from a tenant task (`send_referral_reward_email`).
- **Addition to the plan:** reward coupons are **automatic** (`auto_apply`), so they apply at
  checkout for their own customer without anyone typing the code. `promotions.offer_for` now
  only looks at automatic coupons with no customer list or with the signed-in customer, so many
  personal coupons do not slow down cart pricing. Personal coupons were already kept out of
  public badges.
- **Permission added:** `referrals.referral.approve` (approve or refuse), as well as the two in
  the plan.
- **API:** admin `GET/PATCH /referrals/settings`, `GET /referrals?status=` (counts, top
  referrers, latest 200), `POST /referrals/{id}/approve` and `/refuse` (reason required; 409 at
  the cap or when already decided). Store `GET /store/referrals` (offer; when signed in the
  code, link path and referrals, with friends' first names only) and
  `GET /store/referrals/codes/{code}` (valid, the referrer's first name, the friend's offer).
- **Admin:** Marketing → Referrals (`features/marketing/referrals.tsx`, helpers in
  `referrals-model.ts` with tests): rules form with a plain-language explanation, the list with
  a status filter and Approve or Refuse, and top referrers.
- **Storefront:** `/r/<code>` route handler (checks the code's shape, sets the 30-day `ref`
  cookie, SameSite=Lax, Secure on https, then redirects to `/register?ref=<code>`). The register
  form shows "Referral code (optional)" only when the store runs referrals, filled from the link
  or cookie, and says who invited them and what they get. The account page has the Invite
  friends card (copy, WhatsApp, email, and the device share sheet where there is one).
  Helpers in `lib/referrals.ts` with tests.
- **Tests:** `tests/test_phase14_referrals.py` (8): module gate and settings validation; the
  full flow with coupons (auto-applied to the friend only, nothing before the window, rewarded
  once, email, private friend emails, admin list); link cookie, an unknown code, one referral per
  friend; refusals (same Gmail address, the referrer's address, under the minimum, refunded in
  the window) with reasons; review, approve, the cap at approval, refuse with a reason; the cap
  without review; points rewards; permissions and isolation. E2E: `phase14.spec.ts` step 5.
- **Guide:** [docs/marketing/referrals.md](marketing/referrals.md).

## 6. Marketing consent and segments (module `campaigns`)

- **Consent:**
  - New `MarketingConsent` ledger: channel (email, WhatsApp), address (email or phone), the
    customer if known, opt-in or opt-out, source, time, and IP address or user agent where the
    web gave them.
  - The current state is the latest entry per channel and address.
  - The migration copies the newsletter subscribers in as email opt-ins (source newsletter) and
    the existing marketing opt-outs as opt-outs.
  - The abandoned-cart reminders then read this ledger instead of the old opt-out table.
- **Where consent is asked:**
  - checkout: an unticked "Email me offers" box, and "WhatsApp me offers" when WhatsApp is set
    up;
  - account preferences;
  - the newsletter section;
  - the unsubscribe page;
  - a WhatsApp STOP reply.
- **Segments:**
  - Saved rules, combined with AND:
    - orders count;
    - total spent;
    - last order before or after N days ago;
    - bought a product or category;
    - city or state;
    - has points or none;
    - signed up within N days;
    - opted in to a channel.
  - The editor shows a live count. A segment is worked out when a campaign is sent, not stored
    as a list.
- **Admin:** Marketing → Audience: consent counts per channel, a person's consent history,
  segments, and an export of opted-in emails (CSV, formula-safe). New permissions:
  `campaigns.audience.view` and `campaigns.segment.manage`.
- **Tests:** the migration of old data, the latest-wins rule, each segment rule, consent
  recorded from each source, isolation.

**As built (2026-12-19):**

- **Models** (`apps/campaigns`, migrations `campaigns.0001_initial` with RLS and a same-tenant
  trigger, `campaigns.0002_copy_old_consent`, `promotions.0003_remove_opt_out`):
  `MarketingConsent` (append-only: channel, address, customer, granted, source, IP, user agent)
  and `Segment` (name unique per store, rules as JSON).
- **Change from the plan, the ledger is always on.** Newsletter sign-ups, unsubscribe links and
  STOP replies are recorded even with the module off, so an unsubscribe always counts. The
  module adds only the places that ask (checkout boxes, account card) and the admin screens. A
  store that turns nothing on keeps today's behaviour.
- **Migration:** SQL with the RLS bypass set for the transaction. Newsletter subscribers become
  email yes, `promotions_opt_out` rows email no, both with source "import" and their original
  dates (so the later one wins). Then the old `MarketingOptOut` table is dropped. Cart
  reminders and points expiry notices exclude `email_opted_out_customers()` instead. (The dev
  database had 40 subscribers and no opt-outs; all 40 were copied.)
- **Recording rules:** a choice equal to the current one is not repeated. An unticked checkout
  box records nothing. Email addresses are lower-case; WhatsApp numbers use the Phase 13
  `normalize_phone`. A STOP reply keeps the link to the customer from the number's earlier
  entry. Account deletion removes the customer's entries and those for their email.
- **Sources:** checkout (`marketing_email` and `marketing_whatsapp` on both checkout
  endpoints, recorded by the views with the IP and browser; options say whether to ask),
  account (`GET/PATCH /store/account/marketing`), newsletter, unsubscribe and reply.
- **Segments** (`services.audience`): orders count, total spent (totals less refunds and
  cancelled amounts), last order within or not within N days, bought products or categories,
  city or state (saved addresses or shipping addresses, any case), loyalty points has or none,
  signed up within N days, opted in by email or WhatsApp. Cancelled, unpaid and gift card sale
  orders never count. Up to 12 rules; errors come back per rule as `rules.N.field`.
- **Change from the plan, permissions:** the RBAC vocabulary has no "manage", so
  `campaigns.segment.manage` became `campaigns.segment.edit`. Added
  `campaigns.audience.export` for the CSV, because it is personal data. Each export is audited.
- **API (admin):** `GET /audience` (counts per channel, the latest per address),
  `GET /audience/consents?q=` (history, latest 100), `GET /audience/export` (CSV, formula-safe),
  `GET/POST /audience/segments`, `GET/PATCH/DELETE /audience/segments/{id}`,
  `POST /audience/segments/preview` (count and the first 10).
- **Admin:** Marketing → Audience (`features/marketing/audience.tsx`, helpers in
  `audience-model.ts` with tests): counts and the download, the segment editor (rules by kind,
  product search and category picker, live count with the first emails), and the history search.
- **Storefront:** unticked checkout boxes, the account page's Offers card, and the unsubscribe
  page now speaks of marketing emails (cart reminders and offers).
- **Tests:** `tests/test_phase14_audience.py` (8): the module gate (and a box the store never
  showed records nothing); the migration's SQL against a temporary old table, with the later
  opt-out winning; checkout (unticked records nothing; ticked with IP and browser), account,
  newsletter, unsubscribe link, WhatsApp number check and STOP, with counts and history;
  opt-outs for reminders; every segment rule and AND, validation per rule, the 12-rule cap;
  segment CRUD and names; the CSV (formula-safe, latest choice only); permissions, isolation
  and account deletion. E2E: `phase14.spec.ts` step 6.
- **Guide:** [docs/marketing/audience.md](marketing/audience.md).

## 7. Email campaigns

- **Editor:** a campaign has:
  - a subject, a preheader and a segment;
  - blocks: heading, text (bold, italic and links only), image from the media library, button,
    up to 8 products from the catalog, and a coupon code.

  The blocks are rendered on the server into email-safe HTML with a plain-text part. The same
  renderer drives the editor's preview, so what staff see is what gets sent.
- **Test send:** to the staff member's own email (limited to 5 per 10 minutes, as today).
- **Sending:**
  - Now or at a set time. A beat task starts due campaigns.
  - Recipients are worked out at send time: the segment plus email opt-in, minus anyone who
    unsubscribed. One `CampaignRecipient` row each, so nobody gets it twice.
  - Sent in batches through the store's own SMTP, with a store-set hourly limit (500 by
    default).
  - A failed batch is retried. The campaign can be paused or cancelled while it is going out.
- **Every email has:**
  - the store's name and postal address (the registered address in the tax settings, which
    must be filled in before sending);
  - the unsubscribe link;
  - `List-Unsubscribe` with the one-click POST header.
- **Tracking:**
  - Opens: a 1×1 image with a signed per-recipient token. Apple Mail and others load images
    ahead of time, so opens are shown as approximate.
  - Clicks: each link goes through a signed redirect. The target is fixed inside the signature,
    so this is not an open redirect.
  - Orders placed within 7 days of a click are credited to the campaign.
- **Report:** sent, failed, opened (approximate), clicked, unsubscribed, orders and revenue.
- **Gate:** sending needs the store's own email server, set and tested. Without one, the screen
  explains why and offers only test sends.
- **New permissions:** `campaigns.campaign.view`, `campaigns.campaign.edit` and
  `campaigns.campaign.send`.
- **Tests:**
  - **only opted-in people receive it; an unsubscribe during sending stops later batches;**
  - one email per person;
  - the unsubscribe link and header work;
  - tracking tokens cannot be forged and the redirect cannot be changed;
  - the hourly limit;
  - pause and cancel;
  - attribution;
  - isolation;
  - HTML escaping of every block.

**As built (2026-12-19):**

- **Models** (`apps/campaigns`, migration `campaigns.0003_email_campaigns`, RLS and same-tenant
  triggers on all four tables): `CampaignSettings` (hourly limit, 500), `Campaign` (draft,
  scheduled, sending, paused, sent, cancelled; failures and last error), `CampaignRecipient`
  (unique per campaign and email; queued, sent, failed, skipped; opened, clicked, unsubscribed
  times) and `CampaignOrder` (one per order).
- **Renderer** (`campaigns/render.py`): table layout with inline styles. Text is escaped first,
  then only `**bold**`, `*italic*` and `[label](url)` are turned into markup. Links must be
  `http(s)://` or a store path; quotes and spaces are refused. Image blocks take a media library
  image, product blocks only active products, coupon blocks only active coupons. Errors are keyed
  `blocks.N.field`. The admin preview calls the same function.
- **Sending** (`campaigns/sending.py`, beat task `send-campaigns` every minute): due campaigns
  start (or pause with the reason when the store is not ready), recipients are created once with
  `ignore_conflicts`, and batches of 50 are locked with `skip_locked`. Each batch re-checks the
  status and every recipient's latest consent. One SMTP connection per batch through the new
  `StoreSMTPBackend.send_each`, which reports a refused address per message instead of failing
  the batch. A connection or login error counts a failure; 5 in a row pause the campaign.
- **Gate:** the store's own SMTP enabled with a successful test, the postal address
  (`TaxSettings.address`) and a verified domain. Schedule answers 409 with the reasons.
- **Tracking:** open pixel and click redirect on the store's own domain
  (`/api/v1/store/campaigns/open|click?t=`), tokens signed with their own salt and holding the
  recipient, campaign and (for clicks) the target URL. A bad token records nothing and redirects
  home. The unsubscribe link reuses the Phase 6 unsubscribe page with a token naming the
  recipient; `POST /api/v1/store/marketing/one-click?token=` serves `List-Unsubscribe-Post`.
- **Attribution:** at checkout, the latest click within 7 days by the customer (or the order's
  email) credits the order to that campaign. One campaign per order.
- **Changes from the plan:**
  - the sending permission is `campaigns.campaign.publish` (the RBAC actions have no "send");
    `campaigns.settings.manage_settings` changes the hourly limit;
  - test sends fall back to the platform sender when the store has no server yet, so a store can
    try the editor before setting up email (the page says so); real campaigns never do;
  - a segment used by a campaign can no longer be deleted (409);
  - a failed batch is retried every minute rather than with backoff, up to 5 times, then paused.
- **Admin:** Marketing → Email campaigns: readiness, hourly limit, list, and the campaign page
  (block editor, live server preview in a sandboxed frame, test send, send now or schedule with
  a confirmation showing the number of customers, pause, resume, cancel, report). Guide:
  `docs/marketing/campaigns.md`.
- **Tests:** `tests/test_phase14_campaigns.py` (6): gate and test-send limit; validation and
  escaping of every block; only opted-in people, one email each, the hourly limit, a one-click
  unsubscribe while sending skipping that person, headers and footer; forged and edited tracking
  tokens, another store's token, attribution and the report; pause, resume, 5 server failures,
  cancel, scheduled-for-later and unschedule; segment audience, permissions and isolation. E2E
  step 7 in `phase14.spec.ts`.

## 8. WhatsApp campaigns

- **Setup:** uses the Phase 13 WhatsApp account. Only templates Meta approved in the
  **MARKETING** category can be chosen, loaded with "Load approved templates". The values are
  mapped as in Phase 13, plus a coupon code.
- **Recipients:** the segment plus **WhatsApp marketing opt-in**. Order-update consent does not
  count. A STOP reply records an opt-out for both.
- **Sending:**
  - In batches, with Phase 13's retry rules.
  - Meta limits how many marketing messages one person receives, and its error codes for that
    are recorded as "not delivered (Meta limit)", not retried.
  - Delivery and read receipts come through the existing webhook.
- **Report:** sent, delivered, read and failed with reasons. Clicks are not tracked: links in
  approved templates are fixed by Meta.
- **Cost note:** the screen says that Meta bills marketing messages per message to the store's
  account.
- **Tests:** only marketing opt-ins, a STOP stopping later batches, the per-user limit code not
  retried, the category filter, isolation. No call reaches Meta: the tests use the documented
  responses.
- **Status in the report:** "built to the published API, not yet verified with live keys",
  until the owner tries it.

**As built (2026-12-19):**

- **Same campaigns, a second channel** (migration `campaigns.0004_whatsapp_campaigns`):
  `Campaign.channel` (email or WhatsApp) with `template`, `language`, `params` (what fills each
  `{{n}}`: customer's first name, store name, coupon code, store web address) and `coupon_code`.
  `CampaignRecipient` gains `phone`, `attempts`, `next_try_at` and a link to the Phase 13
  `WhatsAppMessage`. Delivery and read receipts update that message through the existing webhook,
  and the report reads them from it. One message per number per campaign (partial unique
  constraints on email and phone). The same-tenant trigger now covers the message link.
  `CampaignSettings.whatsapp_hourly_limit` defaults to 250. Segments, scheduling, pause, resume,
  cancel and the admin list are shared with email.
- **Gate:** the WhatsApp module on and the account active. Before scheduling, the templates are
  read from Meta again: the template must still be APPROVED in the MARKETING category with as
  many placeholders as chosen values, and a coupon value needs an active coupon.
- **Sending** (`campaigns/whatsapp_sending.py`) in the per-minute campaign task:
  - recipients are the segment plus the latest WhatsApp marketing choice "yes", using that
    choice's number; order-update consent never counts;
  - each person's latest choice is checked again before sending;
  - retries keep Phase 13's 1, 2, 4, 8 minutes, done with `next_try_at` instead of Celery
    retries so the hourly limit still applies; the fifth failure marks the person failed;
  - an account-wide limit (4, 80007, 130429) ends the run;
  - a rejected token pauses the campaign and marks the account as in error.
- **Meta's marketing codes** (error codes page, read 2026-12-19; it says these can come in the
  send response, the webhook, or both, so both are handled):
  - 131049 is recorded as "Not delivered (Meta limit)", not retried, and does not change consent;
  - 131050 records a WhatsApp "no" with the new consent source "WhatsApp setting".
- **Changes from the plan:**
  - 131050 (the person blocked marketing from the business in WhatsApp) is treated as an opt-out.
    The plan only named the per-person limit code;
  - no test sends for WhatsApp;
  - the Marketing tab "Email campaigns" became "Campaigns", with a channel chosen when creating.
- **Admin:**
  - a channel choice when creating;
  - WhatsApp readiness and the hourly limit on the Campaigns page;
  - the WhatsApp editor: segment, "Load approved templates", a value for each placeholder, coupon
    code, a preview of the body with sample values, and the cost note;
  - a report with sent, delivered, read, failed (Meta limit counted separately) and the top
    failure reasons;
  - campaign messages appear as "Campaign" in the Phase 13 message log.

  Guide: `docs/marketing/whatsapp-campaigns.md`.
- **Tests:** `tests/test_phase14_whatsapp_campaigns.py` (4) with Meta's documented responses
  (new fixtures `templates_marketing.json`, `error_marketing_limit.json`,
  `error_marketing_opt_out.json`):
  - the gate, template filtering and the checks before scheduling;
  - only marketing opt-ins (not order updates, not a later "no"), the values sent, and 131050,
    131049 and 130429 in the send response;
  - receipts (delivered, read, 131049 by webhook), a STOP while sending, five failed tries, a
    rejected token;
  - permissions and isolation.

  E2E step 8 in `phase14.spec.ts` (no call to Meta).
- **Status:** built to the published API, not yet verified with live keys.

## 9. Product comparison (module `comparison`)

- **Storefront:**
  - A "Compare" toggle on product cards and the product page. It allows up to 4 products,
    stored in the browser.
  - A floating bar shows the chosen products and links to `/compare?ids=…`.
  - The compare page shows a table: image, name, price, rating, stock, then every attribute any
    of them has (Phase 4 attributes), with differences highlighted and an add-to-cart button.
- **API:** `GET /api/v1/store/compare?ids=` returns only visible products, at most 4, with
  their attributes in the store's attribute order.
- **App:** the same toggle, kept on the device, and a compare screen that scrolls sideways.
- **Tests:** the backend limit, hidden products, mixed categories and attribute order; a
  storefront unit test of the table model; a Flutter widget test.

**As built (2026-12-19):**

- **API** (`catalog/compare.py`, `GET /api/v1/store/compare?ids=`, operation `compare_products`):
  - public, behind `RequiresModule("comparison")`;
  - more than 4 ids is a 400 `too_many`; malformed ids and repeats are ignored;
  - products come from the same visible-products query as the catalog, in the order asked;
  - each product has image, brand, price range, stock, rating and review count (published
    reviews only), its specification values and `variant_id`;
  - attributes: specifications that apply to any of the products' categories (or are global),
    without image and file types, sorted by the store's position, then name.
  - No migration: the module row is added by the post-migrate module sync.
- **Storefront:**
  - `lib/compare.ts`: ids, the table model and `buildRows`;
  - `features/catalog/compare.tsx`: the toggle, the bottom bar and the page table;
  - `/compare` page (noindex);
  - the shared product card takes an optional `cardAction` (sections `RenderContext`), so the
    box appears on listings, builder sections, wishlist and recently viewed.
- **App:**
  - `commerce_core/src/compare.dart`: the store kept on the device per store, the
    `compareIdsProvider`, the repository and `compareRows`;
  - `customer_app/screens/compare_screen.dart`: the `CompareChip` on tiles and the product page,
    the top-bar action with a count, and the `/compare` route.
- **Changes from the plan:**
  - only attributes at least one compared product has get a row (not every attribute of the
    categories);
  - **Add to cart** only for products with one variant and no customization; others get
    **Choose options**, which opens the product page;
  - a "Show only differences" switch on the website;
  - the app uses a chip and a top-bar badge instead of a floating bar.
- **Tests:**
  - `tests/test_phase14_comparison.py` (4): module off, order and values across mixed
    categories, attribute order and hidden non-specification attributes, ratings, the limit,
    hidden and other-store products, bad ids, `variant_id` for products with options;
  - storefront `lib/compare.test.ts` (6);
  - Flutter `customer_app/test/compare_test.dart` (4): the limit, rows, the sideways screen with
    highlights and Remove, and the chip refusing a fifth;
  - e2e step 9 in `phase14.spec.ts`.

  Guide: `docs/marketing/comparison.md`.

## 10. Customer app

- **Account:**
  - points balance, pending points and history;
  - referral code with the share sheet;
  - "email me offers" and "WhatsApp me offers" switches, with WhatsApp order updates next to
    them (the Phase 13 gap).
- **Checkout:**
  - "Use my points" with the discount from the server;
  - gift card codes (add or remove) with the amount each covers;
  - the remainder paid with Razorpay or COD as today.
- **Gift card balance check screen.**
- **Tests:** widget tests with a fake API for each screen. Builds stay compatible with servers
  where the modules are off: nothing is shown, as today.

**As built (2026-12-19):**

- **Shared code** (`commerce_core/src/growth.dart`): models, a repository and providers for points
  (`GET /store/loyalty`), referrals (`GET /store/referrals`), offer choices
  (`/store/account/marketing`), WhatsApp order updates (`/store/account/whatsapp`) and the
  balance check (`POST /store/gift-cards/balance`). `Cart` gains points, the points discount,
  gift cards, the gift card total and the amount due; `OrderRepository` gains `usePoints`,
  `addGiftCard` and `removeGiftCard`; `CheckoutOptions` gains `giftCards`.
- **Account** (`customer_app/screens/growth_screens.dart`), each entry only when the store runs
  the module:
  - **Your points**: to spend, pending, what the balance is worth, the next expiry, history;
  - **Invite friends**: code, link (`https://<store>/r/<code>`), Share (system share sheet),
    Copy link, WhatsApp, and the friends with their status;
  - **Offers and updates**: "Email me offers", "WhatsApp me offers" with its number, and order
    updates on WhatsApp with its number. This closes the Phase 13 gap;
  - **Gift card balance**.
- **Cart and checkout:**
  - "Use N points (₹X off)" on both, with the points discount on its own line;
  - at checkout, gift card codes with what each pays, remove, then "To pay";
  - when cards cover everything: "Paid in full by gift card", no method to choose, and the
    order is placed as `gift_card`;
  - the cash-on-delivery limit is checked against the amount left to pay.
- **Changes from the plan:**
  - a new dependency, `share_plus` 13.3.1, for the share sheet (a debug APK was built to check
    it compiles);
  - the checkout boxes "Email me offers" and "WhatsApp me offers" stay on the website; in the
    app these choices are on the account screen;
  - the order page does not yet list points and gift cards separately (its total is right).
- **Tests:** `customer_app/test/growth_test.dart` (6), against a fake store API that keeps the
  cart's state:
  - no entries when the modules are off, and no calls to their endpoints;
  - the points screen; invite friends; offers and WhatsApp updates switched separately; the
    balance check;
  - checkout: use points, a wrong gift card code, then a card that pays the rest and places
    the order as `gift_card`.

## Out of scope (listed as gaps in the report)

- **SMS** (the owner chose WhatsApp only).
- **Visual drag-and-drop email design.** The editor uses blocks, and full builder sections are
  not rendered in email.
- **A/B testing, automated flows** (welcome series, win-back) beyond the existing abandoned-cart
  reminder, and send-time optimisation.
- **Points and gift cards for marketplace sellers.** Their cost is borne by the store, and
  seller payouts are unchanged. The report states this.
- **Selling gift cards in the app.** The app can redeem them; buying is on the website.
- **Physical gift cards** (printed codes) and gift card use at the POS till.

## Tests

- **Backend:** each step lists its tests. The concurrency tests use real separate database
  connections (transactional tests with threads) for:
  - points redemption;
  - points adjustment;
  - gift card redemption;
  - campaign recipient creation.
- **Web:** unit tests for the points and gift card checkout display, the segment rule editor,
  the email block model and the comparison table.
- **E2E (Playwright):**
  - earn points on a delivered order (with the return window set to 0 for the test) and redeem
    them;
  - issue a gift card and pay part of an order with it;
  - a referral link sign-up;
  - a segment count;
  - an email campaign test send and a real send to a local mail directory, then unsubscribe;
  - comparing 3 products.

  No WhatsApp campaign is sent.
- **Flutter:** step 9 comparison and step 10 screens.
- **Regression at the end:** backend, web, Flutter, and Playwright twice. Then the report and the
  roadmap update.

## Docs

`docs/marketing/` gets a short guide per module: loyalty, gift cards (including the GST note
for the accountant), referrals, campaigns (email server, consent, unsubscribe and the WhatsApp
cost note) and comparison.
