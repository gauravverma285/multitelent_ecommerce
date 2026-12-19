# Referrals

Module **Referrals** (`referrals`), off by default. Turn it on in Settings → Modules, then open
Marketing → Referrals.

Customers invite friends with their own code or link. The friend gets a welcome reward, and the
customer who invited them is rewarded once the friend's first order is final.

## How it works for customers

1. A signed-in customer's account page has an **Invite friends** card with their code (8
   characters, for example `5R6GXYNW`), their link (`https://<your store>/r/5R6GXYNW`) and
   buttons to copy it or share it by WhatsApp or email.
2. A friend who opens the link is taken to sign-up with the code filled in. The link is also
   remembered for 30 days, so the friend can look around first and sign up later. A code can
   also be typed at sign-up. The form says who invited them and what they get.
3. Once the friend **verifies their email**, they get the welcome reward.
4. When the friend's **first order is delivered**, it is checked (see Fraud limits). It then waits
   for the return window (Settings → Checkout), as loyalty points do.
5. About an hour after the window ends, the customer who invited them gets their reward and an
   email. If you ask to approve rewards, it waits for staff instead.

The account card lists the friends who joined (first name only) and where each one is: "Signed
up, waiting for their first order", "Ordered: your reward comes after the return window",
"Rewarded" or "Not eligible". Friends' emails are never shown to the customer.

### In the customer app

Account → **Invite friends** shows the code, the link (your store's address + `/r/<code>`),
the friends who joined and where each one is. **Share** opens the phone's share sheet; **Copy
link** and **WhatsApp** are also there. The entry appears only while the module is on.

## Rewards

| Setting | Meaning |
| --- | --- |
| Invited friend gets | Percent off or an amount off (a coupon for their first order only), loyalty points, or nothing. Default: 10% off. |
| Coupon needs an order of at least | The friend's coupon works on orders of at least this much (items, before discounts). Default ₹500. |
| Customer who invites gets | Percent off or an amount off (a coupon for any later order), loyalty points, or nothing. Default: ₹100 off. |
| Friend's first order must be at least | Items, before discounts, less anything cancelled or refunded. Default ₹500. |
| Rewards a month per customer | Past this, further referrals that month are refused. Default 10. |
| Coupons can be used for (days) | Default 60. |
| Staff approve each reward | Off by default. When on, rewards wait in "Waiting for review". |

Reward coupons are single-use and belong to one customer. They are **applied automatically** at
checkout when that customer is signed in (unless they enter another code). The code is also in
the reward email, and listed under Marketing → Coupons as "Referral welcome" or "Referral
reward". Points rewards need the Loyalty points module. Points given to a friend are added at
once, and points given to the referrer when the reward is given.

The store pays for these rewards, like any coupon. Marketplace sellers' payouts are unchanged.

## Fraud limits

A referral is refused, and the reason is kept, when:

- the friend uses the same email as the customer who invited them (Gmail dots and `+tags` count
  as the same address) or the same phone number (checked at sign-up);
- the friend had already ordered before (not a new customer);
- the first order is below the minimum;
- the first order goes to the inviter's phone number or address (one they saved, or one they
  ordered to);
- the order is cancelled, returned or refunded below the minimum before the reward;
- the inviter has had the monthly number of rewards already;
- staff refuse it (a reason is required).

A friend can be referred only once; a second code is ignored. An unknown code never stops
sign-up.

## Marketing → Referrals

- **Rewards and limits**: the settings above, with a sentence explaining what they mean.
- **Referrals**: counts by status, a filter, and each referral with who invited whom, the order,
  when the reward is due, the coupons or points given, and any refusal reason. With the approve
  permission, staff can **Approve** referrals waiting for review and **Refuse** any undecided
  one.
- **Top referrers**: customers with the most rewarded friends.

Permissions: `referrals.referral.view` (see referrals), `referrals.referral.approve` (approve or
refuse), `referrals.settings.manage_settings` (change the rewards).
