# Store listing text

Drafts for Play Console → Grow users → Store presence → Main store listing. Replace `[[…]]`.
Describe only what the app really does: Play rejects listings that promise missing features.

## Customer app

**App name** (max 30 characters): `[[Store name]]`, for example `Eco Shop`.

**Short description** (max 80 characters):

> Shop [[Store name]] on your phone: browse, order and track deliveries.

**Full description** (max 4000 characters):

> [[Store name]] in your pocket. Browse our full catalogue, save favourites and order in a few
> taps.
>
> • Search and browse products by category, with photos, prices and stock
> • Save items to your wishlist
> • Apply coupon codes at checkout
> • Pay online (UPI, cards, net banking) or choose cash on delivery where available
> • Save delivery addresses for faster checkout
> • Follow every order from confirmation to delivery
> • Get notified when your order ships and is delivered (you choose which updates you want)
>
> Your account is protected with a secure sign-in, and you can delete it at any time from
> My account → Delete account.
>
> Questions? Write to [[support email]].

**Category:** Shopping. **Tags:** pick from Play's list (for example Online shopping).

**Contact details:** email `[[support email]]` (required, shown publicly), website
`https://[[store host]]`, phone optional.

## Seller app

**App name:** `[[Store name]] Seller`.

**Short description:**

> Manage your [[Store name]] shop: orders, products, stock and earnings.

**Full description:**

> The seller app for [[Store name]] marketplace partners.
>
> • See new orders as they arrive and get notified instantly
> • Mark orders shipped and follow deliveries and returns
> • Add and edit products, upload photos and update stock
> • Check your earnings and payouts
>
> For approved [[Store name]] sellers. New sellers can apply on https://[[store host]] under
> “Sell with us”.

**Category:** Business.

## Graphics (both apps)

| Asset | Size | Notes |
|---|---|---|
| App icon | 512 × 512 PNG, 32-bit | Export from the launcher icon (`mobile/tool/make_launcher_icons.py` draws it). |
| Feature graphic | 1024 × 500 PNG or JPG | Store name and a product photo; no device frames needed. |
| Phone screenshots | 2–8, 1080 × 1920 (9:16) suggested | Use real store data, not the demo store. |

### Screenshot list

Customer app:

1. Home page with the store's banner and featured products.
2. A category listing.
3. A product page with photos, price and Add to cart.
4. The cart with a coupon applied.
5. Checkout with address and payment choice.
6. Order details with the delivery status.

Seller app:

1. Orders list with a new order.
2. Order details with Mark as shipped.
3. Products list with stock.
4. Earnings.

Take them on a phone (or the emulator) with a release build pointed at the live store, after the
store has real products. Hide personal data of real customers: use a test order.
