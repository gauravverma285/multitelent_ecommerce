# Razorpay: going live

How a store owner takes online payments live with their own Razorpay account. Everything is set in
the store admin under **Orders → Payments & shipping**. The **Razorpay go-live checklist** on that
page ticks each step as it happens.

## 1. Test first (optional, recommended)

1. In the Razorpay Dashboard, switch to **Test mode** and generate API keys
   (Account & Settings → API Keys). The key id starts with `rzp_test_`.
2. In **Payments & shipping**, enter the key id and key secret, tick **Accept online payments
   with Razorpay** and save. The checklist shows "Test keys: no real money moves."
3. Place an order on the storefront and pay with one of Razorpay's
   [test cards or test UPI ids](https://razorpay.com/docs/payments/payments/test-card-details/).

## 2. Live keys

1. Finish Razorpay's account activation (KYC). Live keys are available only after that.
2. In the Dashboard, switch to **Live mode**, generate API keys and copy the key secret. It is
   shown only once.
3. In **Payments & shipping**, replace the key id (it now starts with `rzp_live_`) and the key
   secret, then save.
4. Secrets are encrypted and never shown again. To change one, type the new value. To keep it,
   leave the field empty.

## 3. Webhook

The webhook tells the store about payments even when the shopper closes the browser before
returning. It also confirms refunds.

1. Dashboard (Live mode) → Account & Settings → **Webhooks** → **Add New Webhook**.
2. **Webhook URL**: `https://<your store domain>/api/v1/store/payments/razorpay/webhook`. Use the
   store's own domain (for example `https://shop.example.com/...`), not the admin address.
3. **Secret**: choose a long random value and enter the same value as **Webhook secret** in
   Payments & shipping.
4. **Active events**: `payment.captured`, `payment.failed` and `refund.processed`.
5. Save. Test mode and live mode have separate webhooks: add one in each mode you use.

The store checks every webhook's `X-Razorpay-Signature` (HMAC-SHA256 of the raw body with this
secret). A webhook with a wrong signature is refused and does not tick the checklist. The step
"A signed webhook received from Razorpay" is ticked by the first webhook that passes the check.

## 4. First live payment

Place a small real order on the storefront and pay. When it is captured, the step "A live
payment received" is ticked. Refund it from the order page if you like: the refund goes back
through Razorpay.

## 5. Settlements and reconciliation

Razorpay pays captured payments into your bank, usually two working days later (T+2), after
deducting its fee and GST on the fee. **Orders → Settlements** shows:

- **Settlements**: each payout to your bank with its UTR, the payments in it (gross), refunds,
  fees, tax and the net amount.
- **Paid but not settled after N days** (3 by default; you can change it): online payments that
  should have been settled by now. Check them in the Razorpay Dashboard. Weekends and bank
  holidays delay settlements.
- **Settled but not matched to this store**: payments or refunds in your settlements with no
  order here. This happens with another website on the same Razorpay account, or a payment
  link made in Razorpay.
- **Razorpay fees by month**.

Each table downloads as CSV.

Settlements are fetched every morning for the last three days. **Fetch now** fetches up to 31
days, for example right after going live. Fetching uses the same API keys (Razorpay's
`/v1/settlements/recon/combined`) and only reads data. Razorpay's docs do not say whether test
keys produce settlement data, so expect the tables to stay empty in test mode.

## Troubleshooting

- **"Razorpay refused the API keys"** on Settlements: the key id and secret do not match, or
  they are test keys for a live account. Enter the live pair again.
- **Webhook step never ticks**: check the URL uses the store's domain and HTTPS. Check the
  secret matches exactly (no spaces). Check the webhook is active in the same mode (test or
  live) as the keys. Razorpay's Dashboard shows each delivery attempt and its response.
- **Paid orders stay "Awaiting payment"**: the shopper paid but neither the return to the store
  nor the webhook arrived. Set up the webhook. Unpaid orders are cancelled after the stock hold
  expires, and a payment that arrives later is refunded automatically if the items are gone.

Built to Razorpay's published API documentation. The settlement reconciliation has not yet been
checked against a live account's data.
