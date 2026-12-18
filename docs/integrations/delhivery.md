# Delhivery

Book Delhivery Surface or Express parcels from an order, request pickups and track parcels. A
store connects its own Delhivery account under **Settings → Integrations**. A marketplace seller
can connect their own in the seller app.

The **Couriers** module must be on. Built to Delhivery's public API reference
(delhivery-express-api-doc.readme.io, read 2026-12-17). It has not yet been tried with a real
account.

## 1. Token

Copy the API token from **Delhivery One → Settings → API Setup**. Generating a new token there
stops the old one at once. For **Test** mode, ask Delhivery's onboarding team for a staging
token. Test mode uses Delhivery's staging environment.

## 2. Warehouse

1. Register the warehouse with Delhivery (**Delhivery One → Settings → Pickup Locations**).
2. In Integrations choose **Connect Delhivery** and fill in:
   - **Mode:** Test or Live.
   - **API token.**
   - **Pickup location name:** exactly as registered. It is case-sensitive.
   - **Pickup PIN code:** the warehouse's PIN, used for rates.
   - **Service:** Surface, Express or both, as on your contract.
   - **Pickup time:** HH:MM, India time; 14:00 when empty.
   - **GSTIN, default weight and box:** optional.

## 3. Test and enable

**Test connection** checks the token and that Delhivery collects from the pickup PIN. Delhivery
itself checks the warehouse name on the first booking and shows its error if the name is wrong.
Testing and checking rates are free. In live mode Delhivery bills a parcel once it is picked up.

## 4. Tracking updates

Delhivery's push (webhook) is set up by their team on request. Give them the update address
from the **Courier settings** card (`https://<your store domain>/api/v1/store/courier-updates`)
and the account's *Tracking update token* (Manage → Show), to be sent in the `x-api-key` header.
Until then, parcels are checked every two hours.

## 5. Notes

- **Label:** the store asks Delhivery for a PDF label. If none comes back, it says to print the
  label in Delhivery One with the waybill number. Delhivery must approve custom labels, so the
  store never draws its own. Check this with live keys.
- **Return to origin:** Delhivery's NDR API has no "return" action. "Return to you" cancels the
  forward parcel, which Delhivery turns into a return.
- **Pickup requests:** one open pickup request per warehouse at a time. A refused pickup request
  is shown to staff and does not undo the booking.
