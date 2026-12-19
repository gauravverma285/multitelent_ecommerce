# Loyalty points

Customers earn points on delivered orders. The store decides how many points they earn and what
a point is worth. Turn on the **Loyalty points** module (Settings → Modules; it must be in the
store's plan), then open **Marketing → Loyalty points**.

## Rules

| Setting | Default | Meaning |
| --- | --- | --- |
| Points per ₹100 | 1 | Earned on what the customer paid for items, after coupons. Shipping earns nothing. Decimals are allowed; each order is rounded down. |
| First order bonus | 0 | Extra points on a customer's first delivered order. |
| Sign-up bonus | 0 | Points when a new customer verifies their email address. |
| Value of 1 point | ₹1 | What a point is worth when it is spent. |
| Minimum points to spend | 100 | Customers can use points at checkout once they have this many. |
| Most of an order points may pay | 50% | Of the items after coupons. At least ₹1 is always left to pay. |
| Points expire after | 12 months | 0 means points never expire. |

The page explains the rules in one line, for example: "A ₹1,000 order earns 10 points, worth ₹10
later (1% back)."

## When points are added

1. **Delivered.** The order's points, and the first-order bonus if any, become **pending**.
2. **The return window passes.** The window is set in Orders → Payments & shipping → Shipping and returns. The pending
   points are then added to the customer's balance. This is checked every hour.
3. **Expiry.** Points expire the set number of months after they are added. Customers who have
   not unsubscribed from marketing email are emailed 14 days before. The oldest points are used
   and expired first.

Guest orders, staff exchange replacements and cancelled orders earn nothing.

## Refunds

- **Before the points are added:** the pending points shrink to match what is still paid. A
  full refund cancels them, including the bonus.
- **After:** the difference is taken back. If the customer has already spent the points, the
  balance goes down to zero and no further; the history notes what could not be taken back.

## Changing a customer's points

Find the customer by email, name or phone, then add or remove points with a reason. Customers see
the reason in their history. Removing more points than the customer has is refused.

| Permission | Allows |
| --- | --- |
| *loyalty.points.view* | See balances and history. |
| *loyalty.points.edit* | Adjust points. |
| *loyalty.settings.manage_settings* | Change the rules. |

The owner role has all three. Other roles need them assigned in Access → Roles.

## What customers see

- "Earn N points once delivered" on product pages and in the cart.
- On the account page:
  - points to spend and what they are worth;
  - pending points;
  - the next expiry;
  - the last 10 entries of their history.

- In the cart and at checkout, signed-in customers with points see "Use N points (₹X off)".
  Below the minimum they see why, for example "You have 25 points. You can use points once you
  have 100."

## Spending points

- **How much:** ticking "Use N points" uses the whole balance, up to the store's percent of the
  items after coupons, in whole points. At least ₹1 is always left to pay, so online payment
  still works. The store cannot choose a smaller number for the customer; the customer can
  untick it.
- **On the order:** the points show as their own "Points (N)" line, to the customer and in the
  admin order page. They are a discount: GST is worked out on what is left to pay, and points
  are not earned on the part paid with points.
- **Checked again when the order is placed:** if the balance changed since the cart was
  priced (for example in a second tab), the order uses what is available now, or none.
- **Cancelled orders** give all the points back. **Refunds** give back the same share of the
  points as the share of the order refunded; points are never given back twice. Restored
  points are a new lot that expires on the store's usual rule.
- **Marketplace stores:** the store pays for points. Sellers are paid, and commission is
  worked out, as if no points were used.
- **Guests and staff manual orders** cannot use points.

## In the customer app

Account → **Your points** shows the points to spend, pending points, the next expiry and the
history, as on the website. The cart and checkout have the same "Use N points" box, and the
points discount is shown on its own line. The entry appears only while the module is on.
