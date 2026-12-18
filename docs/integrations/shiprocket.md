# Shiprocket

Book parcels with Shiprocket's couriers from an order, print the courier's label, and get
tracking updates. A store connects its own Shiprocket account under **Settings → Integrations**.
A marketplace seller can connect their own account in the seller app (truck icon).

The **Couriers** module must be on (Modules). Built to Shiprocket's published API
(apidocs.shiprocket.in, read 2026-12-17). It has not yet been tried with a real account.

## 1. Keys

1. In Shiprocket open **Settings → API → Configure → Create an API User**. Use an email address
   that is not already a Shiprocket login, and set a password.
2. In Integrations choose **Connect Shiprocket** and enter that API user's email and password.
   The password is encrypted and never shown again.

## 2. Pickup address

1. Add your warehouse in Shiprocket under **Settings → Pickup Addresses**.
2. Type its nickname exactly as shown there in **Pickup location**.
3. Optionally set a default parcel weight and box size. They are used for products without a
   weight or packed size, which you set in the product editor.

## 3. Test and enable

**Test connection** signs in, checks that the pickup nickname exists and reads the wallet
balance. It does not book anything. **Enable** is possible only after a test passes. The
**Check rates** panel then quotes a parcel for free.

Shiprocket has no test mode. **Booking a shipment creates a real shipment and is charged to your
Shiprocket wallet.**

## 4. Tracking updates (webhook)

1. Integrations shows a **Courier settings** card with the update address:
   `https://<your store domain>/api/v1/store/courier-updates`.
2. Open the Shiprocket account (Manage) and press **Show** next to *Tracking update token*.
3. In Shiprocket's webhook settings (Settings → API → Webhooks), enter the address and put the
   token in the `x-api-key` header.

Parcels are also checked every two hours, so a missed update only delays the status.

## 5. Using it

- **Ship an order:** on the order page choose **Ship with a courier**. Pick the account,
  quantities and size, get rates, choose one and book. A pickup is requested unless you untick
  it.
- **Label and tracking:** the label opens from the shipment, and tracking scans appear on the
  order for staff and the customer.
- **Delivery problems:** failed deliveries and returns to the store are listed under
  Orders → Delivery problems. From there you can ask for another attempt, return the parcel to
  you, or mark it received back.
- **Checkout rates:** shipping at checkout can use the courier's cheapest or fastest rate plus a
  margin (Courier settings). Shipping zones take priority, and the flat fee is used if the
  courier does not answer within 5 seconds.
