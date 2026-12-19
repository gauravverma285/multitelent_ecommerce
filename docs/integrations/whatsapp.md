# WhatsApp order updates (Meta Cloud API)

Send order updates on WhatsApp from the store's own WhatsApp Business number, to customers who
opted in. Set it up under **Settings → Integrations**. The **WhatsApp** module must be on.

Built to Meta's published Cloud API documentation (Graph API v27.0, read 2026-12-18). It has not
yet been tried with a real WhatsApp Business account. Meta bills the store's account per message.

## 1. Meta setup

1. Create a Meta app with the WhatsApp product and add your business phone number
   (developers.facebook.com).
2. From **WhatsApp → API Setup**, note the **Phone number ID** and the
   **WhatsApp Business Account ID**.
3. In Business Settings → System users, create a system user and generate a **permanent access
   token** with `whatsapp_business_messaging` and `whatsapp_business_management`.
4. Copy the **App secret** from App settings → Basic. It is used to check that webhooks come
   from Meta.
5. In WhatsApp Manager, create **message templates** for the updates you want to send. Only
   templates Meta approved can be sent.

## 2. Connect

In Integrations choose **Connect WhatsApp (Meta Cloud API)** and enter the four values. **Test
connection** reads the phone number's display number, verified name and quality rating. Then
**Enable** the account.

## 3. Choose the updates

The **WhatsApp order updates** card on the same page has these settings:

- **Send from:** the enabled account.
- **Offer it at checkout and in customers' accounts:** customers see an unticked "Send me updates
  about this order on WhatsApp" box at checkout and an "Order updates on WhatsApp" card on their
  account page.
- **Events:** order confirmed, shipped, out for delivery, delivered, delivery failed and refund
  issued. For each one, turn it on, then choose the template ("Load approved templates") and its
  language. Map each `{{1}}`, `{{2}}`… to a value: customer name, order number, amount (order
  total, or the refund), courier, tracking number (AWB), order page link or store name.

## 4. Webhook (receipts and STOP)

1. In the Meta app open **WhatsApp → Configuration** and set:
   - **Callback URL:** `https://<your store domain>/api/v1/store/whatsapp-webhook`;
   - **Verify token:** the one shown on the card (press **Show**).
2. Subscribe to the **messages** field.

This brings delivery and read receipts, and customers' **STOP** replies, which switch their
updates off.

## Notes

- Messages go only to customers who opted in. Each event is sent at most once per order or
  parcel.
- If a mapped value is empty (for example no AWB yet), nothing is sent and the message is logged
  as failed with the reason.
- Guests get the store's address as the order page link. Their private order link is not sent
  to a third party.
- Rate limits are retried with back-off. A rejected token marks the account "needs attention".
- The order page shows the WhatsApp messages sent for that order.
- The customer mobile app has no WhatsApp switch yet. Customers use the website.

## Campaigns (Phase 14)

The same account can send **marketing** campaigns to customers who agreed to WhatsApp offers
(separate from order updates). They use templates in the **Marketing** category, which Meta
bills per message. See [WhatsApp campaigns](../marketing/whatsapp-campaigns.md).
