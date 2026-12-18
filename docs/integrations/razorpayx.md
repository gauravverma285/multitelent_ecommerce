# RazorpayX seller payouts

Pay marketplace sellers' balances to their bank account or UPI id from the store's RazorpayX
account, after staff approve each payout. Set it up under **Settings → Integrations** and
**Marketplace → Payouts**. Needs the **Multivendor** module and the marketplace switched on.

Built to Razorpay's published RazorpayX API documentation (read 2026-12-18). It has not yet been
tried with a real RazorpayX account. RazorpayX charges its own fees per payout.

## 1. RazorpayX setup

1. Activate RazorpayX for your business, then in **Account & Settings → API Keys** generate a key
   id and key secret.
2. RazorpayX accepts API calls only from allow-listed IP addresses. Add this platform's server IP
   under **Account & Settings → Developer controls**, or every call is refused.
3. Note the **RazorpayX account number** that payouts are paid from. It is under RazorpayX
   dashboard → My Account, and is not a seller's account.

## 2. Connect

In Integrations choose **Connect RazorpayX Payouts** and enter:

- the key id and key secret;
- a **webhook secret** of your choice (used in step 4);
- the account number.

**Test connection** makes a free read of your payouts, which also checks the account number.
Then **Enable** it.

## 3. Payout settings

In **Marketplace → Payouts**, set:

- **Pay from:** the RazorpayX account.
- **Minimum payout:** smaller balances wait for the next round. ₹500 by default.
- **Bank transfer mode:** IMPS or NEFT. Payouts to a UPI id use UPI.

## 4. Webhook

Add a webhook in **RazorpayX → Account & Settings → Webhooks** with:

- **URL:** `https://<your store domain>/api/v1/store/razorpayx-webhook`;
- **Secret:** the same webhook secret as in step 2;
- **Events:** `payout.processed`, `payout.reversed`, `payout.failed`, `payout.rejected` and
  `payout.updated`.

Payouts still processing after 30 minutes are also checked every hour.

## 5. Paying sellers

1. **Propose payouts:** one payout per approved seller whose available balance reaches the
   minimum and who has no payout in progress. The amount leaves their available balance at once.
2. **Approve:** staff with *Approve, cancel and retry automatic seller payouts* tick payouts and
   approve them. Each is then sent to RazorpayX.
3. **Paid:** the bank reference (UTR) is recorded and the seller is notified.
4. **Cancelled, failed or reversed:** the amount returns to the seller's balance and the seller
   is notified.

A payout is never paid twice. Every retry sends the same idempotency key and request.

If RazorpayX could not be reached, the payout stays **Approved** with a note. Press **Retry**,
which is safe. **Cancel** is refused, because RazorpayX may already have it.

## Sellers' payout details

Sellers choose **Bank account** (from their application) or a **UPI id** in the seller app
(Earnings → Payout details).

- Changing the bank needs the account number again.
- Every change is emailed to the seller.
- Details cannot change while a payout is being paid.
- The payouts list warns staff when a seller changed details after a payout was proposed.

Recording a manual bank transfer stays available on the same page.

## Not verified yet

- Payouts to a UPI id use `mode: "UPI"`. Razorpay's create-payout page lists only NEFT, RTGS and
  IMPS, but its own webhook example shows a UPI payout. Confirm this with the first live payout.
