# Marketing audience

Module **Marketing audience** (`campaigns`), off by default. Turn it on in Settings → Modules,
then open Marketing → Audience. [Email campaigns](campaigns.md) send to the people and segments
kept here.

## Consent

Every choice about offers is kept as a record: the channel (email or WhatsApp), the address
(email, or WhatsApp number), the customer when known, yes or no, where it was made, the time,
and the IP address and browser where the website gave them. Records are never changed or
removed (except when the customer deletes their account). **The latest record for an address
is the one that counts.**

Where choices are made:

| Where | What is recorded |
| --- | --- |
| Checkout | "Email me offers and news" and, when WhatsApp is set up, "WhatsApp me offers". Both boxes start **unticked**. A ticked box is a yes; an unticked box records nothing (not asking is not a "no"). |
| Account page → Offers | Yes or no for email, and for WhatsApp with the number. |
| Newsletter section | Signing up is a yes for email. |
| Unsubscribe link in an email | A no for email. The page asks for a button press, so email scanners that open links do not unsubscribe anyone. |
| WhatsApp reply STOP | A no for WhatsApp offers (and, as before, for order updates). |

Offers are separate from order updates. Agreeing to order updates on WhatsApp is not agreeing to
offers, and turning offers off does not stop order emails.

These are recorded whether or not the module is on: newsletter sign-ups, unsubscribe links and
STOP replies. With the module off, checkout and the account page do not ask.

**Cart reminders and points expiry notices** go to everyone except customers whose latest email
choice is "no", as before. They now read these records instead of the old unsubscribe list.

**Earlier records** were copied in when this was installed: newsletter subscribers as email yes
and cart-reminder unsubscribes as email no, with their original dates (shown as "Copied from
earlier records").

### In the customer app

Account → **Offers and updates** has the "Email me offers" and "WhatsApp me offers" switches
(each change is recorded with the source "Account page", as on the website), and next to them the switch for **order
updates on WhatsApp** (Phase 13). They are separate: turning one on or off never changes the
others. The entry appears when the store runs Marketing audience or WhatsApp; each part appears
only when the store offers it.

## Marketing → Audience

- **Consent**: how many addresses say yes and no, per channel, and the number of customer
  accounts.
- **Download email opt-ins (CSV)**: email, name, when and where they said yes, for addresses whose
  latest choice is yes. Cells that start with `=`, `+`, `-` or `@` get a leading `'` so
  spreadsheets do not run them as formulas. Each download is written to the audit log.
- **Consent history**: find an email or phone number and see every choice, newest first.
- **Segments**: see below.

Permissions: `campaigns.audience.view` (counts, history, segments), `campaigns.audience.export`
(the CSV), `campaigns.segment.edit` (create, change and delete segments).

## Segments

A segment is a set of rules. A customer is in it when they match **every** rule. The editor
shows how many customers match now, and the first 10, as you change the rules. A segment is
worked out each time it is used, never saved as a list, so it is always up to date.

| Rule | Meaning |
| --- | --- |
| Number of orders | At least or at most N orders. Cancelled, unpaid and gift card purchase orders do not count. |
| Total spent | At least or at most ₹N: order totals less refunds and cancelled items. |
| Last order | Ordered in the last N days, or not in the last N days (customers who never ordered are in neither). |
| Bought a product or category | Any order (not cancelled or unpaid) with one of the chosen products, or a product in one of the chosen categories. |
| City or state | A saved address or an order's shipping address in one of the places (capital letters do not matter). |
| Loyalty points | Has points to spend, or has none. |
| Signed up | Created their account in the last N days. |
| Agreed to offers | Their latest choice is yes for email (their account email) or WhatsApp. |

Up to 12 rules per segment. Only active customer accounts are counted; people who signed up
to the newsletter without an account are in the consent records and the export, not in segments.
