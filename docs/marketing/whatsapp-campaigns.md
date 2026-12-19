# WhatsApp campaigns

Part of the **Marketing audience** module (`campaigns`). WhatsApp campaigns also need the
**WhatsApp** module and the store's own WhatsApp Business account (see
[WhatsApp order updates](../integrations/whatsapp.md)).

> **Status:** built to Meta's published WhatsApp Cloud API documentation (messages, message
> templates and error codes, read 2026-12-18 and 2026-12-19). **Not yet verified with live
> keys.** Try it with a small segment first.

A WhatsApp campaign sends one **approved marketing template** to the customers who agreed to
WhatsApp offers, or to a segment of them. Messages go from the store's own WhatsApp number, and
**Meta bills the store's WhatsApp Business account for each marketing message**.

## Before the first campaign

The Campaigns page says what is missing:

1. Turn on the **WhatsApp** module (Settings → Modules).
2. Connect and test the WhatsApp account, then choose it in Settings → Integrations → WhatsApp.
3. In WhatsApp Manager, create a message template in the **Marketing** category and wait for Meta
   to approve it. Only approved marketing templates can be chosen. Utility templates (used for
   order updates) and pending or rejected ones are not offered.

## Who gets it

Only customers whose latest choice is **yes to WhatsApp offers**, from the checkout box "WhatsApp
me offers" or the Offers section of their account page. **Agreeing to order updates on WhatsApp
does not count.** Each number gets the message once per campaign.

A customer stops offers by:

- replying **STOP**, which turns off both offers and order updates;
- turning offers off on their account page;
- blocking marketing messages from the store inside WhatsApp. Meta then refuses the message (error
  131050), and the store records a "no" for WhatsApp offers, with the source "WhatsApp setting".

## Writing a campaign

On Marketing → Campaigns, create a campaign and choose **WhatsApp** as the channel. Then:

1. Pick **Who gets it**: everyone who agreed, or a segment.
2. Press **Load approved templates** and choose one.
3. For each placeholder (`{{1}}`, `{{2}}`, …) choose what fills it:

   | Value | What is sent |
   | --- | --- |
   | Customer's first name | The first name on their account ("there" when there is none). |
   | Store name | The store's name. |
   | Coupon code | The coupon code you enter. It must be an active coupon. |
   | Store web address | The store's verified web address. |

The preview shows the template's text with sample values. The header, footer and buttons are the
ones Meta approved in the template.

There are no test sends for WhatsApp campaigns.

## Sending

**Send now**, or schedule a date and time. Before scheduling, the store asks Meta for the
account's templates again. A template that is no longer approved, or a template whose number of
placeholders no longer matches the chosen values, stops the campaign from being scheduled.

Sending works like email campaigns, at its own pace (**WhatsApp messages per hour**, 250 by
default). Meta also limits how many different people a number can reach in a day: 250 for a new
number, more as the number earns a good quality rating. Before each message, the person's latest
choice is checked again, so someone who sent STOP while the campaign was going out is skipped.
Pause, Resume and Cancel work as they do for email.

When Meta answers with a problem:

| Meta's answer | What happens |
| --- | --- |
| Rate limits (codes 4, 80007, 130429, 131056) or a WhatsApp server error | The person waits and is tried again after 1, 2, 4, then 8 minutes. The fifth failure marks them failed. An account-wide limit also ends the run; sending continues the next minute. |
| **131049**: not delivered "to maintain healthy ecosystem engagement" | Meta limits how many marketing messages one person receives. Shown as **Not delivered (Meta limit)**; not retried (Meta advises waiting at least 24 hours). The person's choice is unchanged. |
| **131050**: the person stopped marketing messages from the store | Not retried. A "no" for WhatsApp offers is recorded. |
| The access token is rejected | The campaign pauses, and the account is marked as needing a new test. Fix the keys, test the account, then Resume. |

Meta can report these when the message is sent, later through the webhook, or both. Both are
handled.

## Report

| Figure | Meaning |
| --- | --- |
| Recipients | People on the list when it started. |
| Sent | Messages WhatsApp accepted (and how many are still waiting). |
| Delivered | Delivered to the phone (from the webhook). |
| Read | Read. Only counted when the person has read receipts on. |
| Failed | Not delivered, with **Not delivered (Meta limit)** counted separately, and the most common reasons listed. |
| Skipped | People who turned offers off before their turn, or who were left when the campaign was cancelled. |

Clicks are not counted: links in approved templates are fixed by Meta. Delivery and read receipts
need the webhook set up as described in the WhatsApp setup guide.

Campaign messages also appear in the WhatsApp message log (Settings → Integrations → WhatsApp)
with the event "Campaign".
