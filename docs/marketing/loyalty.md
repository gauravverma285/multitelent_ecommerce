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
| Minimum points to spend | 100 | Used when spending points at checkout arrives. |
| Most of an order points may pay | 50% | Of the items after coupons, when spending arrives. |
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

Spending points at checkout is the next step of Phase 14 and is not available yet.
