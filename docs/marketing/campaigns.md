# Email campaigns

(For campaigns on WhatsApp, see [WhatsApp campaigns](whatsapp-campaigns.md).)

Part of the **Marketing audience** module (`campaigns`), off by default. Turn it on in
Settings → Modules, then open Marketing → Campaigns and create a campaign with the Email
channel.

A campaign is one email sent to the customers who agreed to receive offers (see
[audience](audience.md)), or to a segment of them. It goes out from **the store's own email
server**, never through the platform's shared sender.

## Before the first campaign

The Campaigns page lists what is missing. Sending needs all three:

1. **The store's own email server**, set up and tested in Settings → Email. The test there must
   have succeeded.
2. **The store's postal address** (Settings → Tax, registered address). Every campaign email shows
   it, as anti-spam rules require.
3. **A verified web address** for the store, used for every link in the email.

Without these you can still write campaigns, preview them and send yourself tests.

**Emails per hour** (500 by default, 1 to 10,000) is the steady pace of sending. Mail providers
limit how many emails one account sends; set it under your provider's limit. All of the store's
campaigns share it.

## Writing a campaign

Create a campaign with a name (only staff see it), then fill in:

- **Subject** and **Preview text** (shown after the subject in most inboxes);
- **Who gets it:** everyone who agreed, or one of your segments. Only customers whose latest choice
  is "yes" to email offers ever receive a campaign;
- **Blocks**, in order (up to 30):

| Block | What it shows |
| --- | --- |
| Heading | A large line of text. |
| Text | Paragraphs. `**bold**`, `*italic*` and `[link text](https://…)` are understood; anything else, HTML included, is shown as typed. A blank line starts a new paragraph. |
| Image | An image from the media library, with a description for people who can't see images and an optional link. |
| Button | A button with your text and link. |
| Products | Up to 8 active products with their picture, name, price and a link. |
| Coupon code | An active coupon's code, shown large, with a line above it. |

Links must start with `https://`, `http://` or `/` (a page of your store, such as `/c/sale`).

The preview beside the editor is made by the same code that makes the real email, so what you
see is what is sent. The store name, postal address, the reason the customer is getting the
email and an unsubscribe link are added at the bottom of every email.

**Send me a test** sends the saved draft to your own email with "[Test]" before the subject (5 per
10 minutes). If the store has no email server yet, the test goes through the platform's sender,
and the page says so.

## Sending

**Send now**, or pick a date and time and **Schedule**. Both ask for confirmation with the number
of customers who would get it. Once a campaign is scheduled it can no longer be edited;
**Back to draft** undoes the scheduling.

When it starts, the list of recipients is fixed: the segment's customers, opted in to email at
that moment, one email per address. Sending then goes in batches at the hourly pace. Before each
batch the campaign's status is checked again, and before each email the customer's latest choice
is checked again: someone who unsubscribes while the campaign is going out is skipped.

- **Pause** stops after the current batch; **Resume** carries on.
- **Cancel** stops for good: emails not yet sent are marked skipped.
- If the store's email server cannot be reached or refuses the login, the batch is tried again
  the next minute. After 5 failures in a row the campaign is paused with the server's error on
  the page. Fix the server settings, then Resume.
- An address the server refuses is marked failed and not tried again.

If the store stops being ready (for example the email server settings are removed) before a
scheduled campaign starts, it is paused with the reason.

## Unsubscribing

Every email has:

- an **Unsubscribe** link at the bottom. It opens the store's unsubscribe page, which asks for a
  button press (so email scanners that open links do not unsubscribe anyone);
- the `List-Unsubscribe` and `List-Unsubscribe-Post` headers, so mail apps (Gmail, Apple Mail,
  Outlook) can show their own unsubscribe button, which works with one press.

Either way a "no" for email offers is recorded, with source "unsubscribe link", and the campaign
counts the unsubscribe. Order emails are not affected.

## Report

Shown once a campaign starts:

| Figure | Meaning |
| --- | --- |
| Recipients | Customers on the list when it started. |
| Sent | Emails the server accepted (and how many are still waiting). |
| Opened | Emails whose images were loaded. **Approximate:** some mail apps load images ahead of time, others block them. |
| Clicked | Recipients who clicked at least one link. |
| Unsubscribed | Recipients who unsubscribed from this email. |
| Orders, Revenue | Orders placed within **7 days of a click** in this campaign, and their total. An order counts for one campaign only: the one clicked last. |

Opens and clicks are counted through the store's own web address. The click link carries a signed
token holding the real address; it cannot be changed to send people elsewhere, and a changed or
broken token goes to the store's home page.

## Permissions

| Permission | Allows |
| --- | --- |
| `campaigns.campaign.view` | See campaigns and reports. |
| `campaigns.campaign.edit` | Create, edit and delete drafts; send tests. |
| `campaigns.campaign.publish` | Send, schedule, pause, resume and cancel. |
| `campaigns.settings.manage_settings` | Change the emails-per-hour limit. |
