# Gift cards

Module **Gift cards** (`gift_cards`), off by default. Turn it on in Settings → Modules, then
open Marketing → Gift cards.

A gift card has a secret code and a balance in rupees. The store can issue cards, sell them
on the storefront, and take them as payment at checkout.

## Issuing a card

Fill in:

| Field | Meaning |
| --- | --- |
| Amount | ₹1 to ₹1,00,000. |
| Recipient name and email | Leave the email empty to hand the code over yourself (for example printed in a card). |
| From | Shown in the email ("Ravi sent you a ₹500 gift card"). Empty = the store's name. |
| Send on | Empty = now. Otherwise the card is emailed at about 9 am on that day (checked every 15 minutes). |
| Message | Shown in the email. |
| Staff note | Only staff see it. |

The code is shown **once**, for example `K7QM-2XRA-9HCT-PW4N`. Copy it then if you need it. After
that the admin shows only the last 4 characters. The recipient's email has the full code, the
value, the expiry date and a link to the balance page.

Codes use letters and digits that cannot be confused (no 0, O, 1, I or L). Customers may type a
code in small letters, with or without dashes or spaces.

## Expiry

A new card lasts 12 months by default. Change this under **Rules** (12 to 120 months); cards already
issued keep their date. A card can be used until the end of its expiry day. Each night,
expired cards are closed and the value left on them is written to the card's history.

## Managing cards

Find a card by its full code, its last 4 characters, or the recipient's name or email. For a
card you can:

- **Disable** it (for example if the code was shared by mistake) and **enable** it again;
- **Adjust** the balance up or down, with a reason;
- **Resend the email** to the recipient (active cards only);
- see its **history**: issued, adjustments, expiry, and later spending and refunds.

The totals show how many cards are active and how much value is still unspent. That amount is
owed to customers.

| Permission | Allows |
| --- | --- |
| *gift_cards.card.view* | See cards and their history. |
| *gift_cards.card.create* | Issue cards and resend emails. |
| *gift_cards.card.edit* | Disable, enable and adjust cards. |
| *gift_cards.settings.manage_settings* | Change the rules. |

The owner role has all four. Other roles need them assigned in Access → Roles.

## Balance check

Customers check a card at `/gift-cards/balance` on the storefront (linked from the card's
email). It shows the last 4 characters, the balance, the expiry date, and whether the card is
disabled or expired. To stop codes being guessed, each connection (IP address) may check 10
times an hour, and every unknown code is logged (without the code).

## Selling gift cards online

Under **Rules**, tick **Sell gift cards on the storefront** and set:

- the **amounts offered** (up to 6, for example 500, 1000, 2000);
- whether customers may choose **another amount**, and the smallest and largest.

The storefront page is `/gift-cards`; a **Gift cards** link appears in the store's footer
while selling is on. Customers must be signed in. They choose an amount, the recipient's name and
email, who it is from, a message and, if they like, a date to send it. They pay online only:
cash on delivery and other gift cards cannot pay for a gift card.

When the payment arrives the card is created and emailed (on the chosen date, at about 9 am).
The buyer is told by email when it has been sent. The order shows as **confirmed** until then
and **delivered** once the card has gone. In the orders list it is marked "gift card sale".

- A gift card order gets a **receipt**, never a tax invoice, and earns no loyalty points.
- **Before the card is sent**, the customer or the store can cancel the order: the payment is
  refunded and the card is cancelled.
- **After it is sent**, only staff can refund, from the order page, and only up to the value
  left on the card. The refunded value is taken off the card and the card is disabled.

## Paying with gift cards

At checkout, customers enter a code under **Gift card code** (up to 5 cards on one order). The
card that expires first is used first. Each card pays as much as it can.

- If the cards cover the whole order, checkout says "Paid in full by gift card" and the order
  is paid at once.
- Otherwise the rest is paid online or by cash on delivery (the cash on delivery limits apply
  to what is left).
- Gift cards cannot pay for made-to-order items that take a deposit.
- A card used at checkout is charged when the order is placed. If the order is cancelled, or
  the online payment is not completed in time, the value goes back on the card.
- **Refunds** go back over the order's payments, newest first. The part paid by a gift card
  goes back on that card, not to a bank, and appears in the card's history. A refund to an
  expired card makes it usable again for at least a month.
- The order page shows each card used (last 4 characters), to the customer and in the admin.

Wrong codes are limited to 10 tries an hour per connection and 5 per cart.

### In the customer app

- At checkout, customers enter gift card codes and see what each card pays, then pay the rest
  online or cash on delivery. When the cards cover everything, the app says "Paid in full by
  gift card" and there is no payment method to choose.
- Account → **Gift card balance** checks a card, with the same limit of 10 checks an hour.
- Buying gift cards is on the website only.

## Tax

A gift card is a payment, not a discount. Under the GST rules for vouchers, tax is charged when
the card is spent on goods, not when it is sold or issued. So an order paid with a gift card
has the same GST invoice as any other, and gift card sales are left out of the GST report. Please confirm this treatment with your
accountant.

## Security notes for the platform operator

- The database stores a keyed fingerprint (HMAC) of each code to find it, and the last 4
  characters. The full code is also stored encrypted with the payment key, only so that
  scheduled and repeated emails can be sent.
- The fingerprint key is `GIFT_CARD_CODE_KEY`, or `DJANGO_SECRET_KEY` when it is not set. It
  must never change once cards exist. See docs/operations.md, "Keys".
