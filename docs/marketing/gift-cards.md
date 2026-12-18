# Gift cards

Module **Gift cards** (`gift_cards`), off by default. Turn it on in Settings → Modules, then
open Marketing → Gift cards.

A gift card has a secret code and a balance in rupees. In this release the store issues cards;
selling them on the storefront and paying with them at checkout come in the next step of
Phase 14.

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

## Tax

A gift card is a payment, not a discount. Under the GST rules for vouchers, tax is charged when
the card is spent on goods, not when it is issued. Please confirm this treatment with your
accountant.

## Security notes for the platform operator

- The database stores a keyed fingerprint (HMAC) of each code to find it, and the last 4
  characters. The full code is also stored encrypted with the payment key, only so that
  scheduled and repeated emails can be sent.
- The fingerprint key is `GIFT_CARD_CODE_KEY`, or `DJANGO_SECRET_KEY` when it is not set. It
  must never change once cards exist. See docs/operations.md, "Keys".
