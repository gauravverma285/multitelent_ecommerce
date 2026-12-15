"""Starter text for store policies.

These are drafts for the store to review, not legal advice. ``[[...]]`` marks details the store
must fill in; a policy cannot be published while any marker is left. ``{store}`` is replaced with
the store's name.
"""

from __future__ import annotations

TEMPLATES: dict[str, tuple[str, str]] = {
    "terms": (
        "Terms and conditions",
        """These terms apply to every purchase from {store} ("we", "us"). By placing an order you
agree to them.

# Orders

- An order is a request to buy. It is accepted when we confirm it by email or in the app.
- We may cancel an order before dispatch, for example if an item is out of stock or the price
  shown was wrong. Any amount you paid is then refunded in full.
- Prices are in Indian rupees and include taxes unless the checkout shows them separately.

# Payment

Payments are processed by our payment provider. We never see or store your full card details.

# Delivery

Delivery times are estimates. See our shipping policy for areas served and charges.

# Returns and refunds

See our refund and returns policy.

# Your account

Keep your password private. You are responsible for orders placed from your account.

# Grievance officer

Under the Consumer Protection (E-Commerce) Rules, 2020, you can contact our grievance officer:

- Name: [[grievance officer name]]
- Email: [[grievance officer email]]
- Phone: [[grievance officer phone]]

We acknowledge complaints within 48 hours and resolve them within one month.

# Seller details

{store} is operated by [[legal business name]], [[registered address]].

# Changes

We may update these terms. The version published here when you place an order applies to that
order.

# Governing law

These terms are governed by the laws of India. Courts at [[city]] have jurisdiction.
""",
    ),
    "privacy": (
        "Privacy policy",
        """This policy explains what personal data {store} collects, why, and your choices. It
covers our website and mobile apps.

# What we collect

- Account details: name, email address, phone number and password (stored only as a secure hash).
- Delivery addresses you save or enter at checkout.
- Orders, payments status, returns and support messages.
- For push notifications in our app: a device token from Google Firebase.

We do not collect your location and we do not show third-party advertising.

# Why we use it

- To process and deliver your orders and handle returns and refunds.
- To send order updates by email and, if you allow it, push notifications.
- To keep your account secure and prevent fraud.
- To meet legal obligations such as tax invoices.

Marketing emails are sent only if you subscribe, and every email has an unsubscribe link.

# Who we share it with

Only with service providers that help us run the store, and only what they need:

- the payment provider, to take payments;
- delivery partners, to deliver orders;
- our hosting and email providers;
- Google Firebase, to deliver push notifications.

We do not sell your personal data.

# How long we keep it

Order and invoice records are kept as long as tax law requires. Other data is kept while your
account is active.

# Deleting your account

You can delete your account yourself: in the app or on our website, sign in, open My account
and choose Delete account. This removes your name, email address, phone
number, password, saved addresses, wishlist, cart, reviews and push-notification settings at once.
Records of orders you placed stay, because tax law requires them.

# Your rights

Under the Digital Personal Data Protection Act, 2023 you can ask to access, correct or erase your
personal data and to withdraw consent. Contact: [[privacy contact email]].

# Grievance officer

[[grievance officer name]], [[grievance officer email]].

# Changes

We will post any change here and update the date below.

Last updated: [[date]].
""",
    ),
    "refund": (
        "Refund and returns policy",
        """# Returns

- You can request a return within [[number]] days of delivery from your account's order page.
- Items must be unused, in their original packaging, with tags attached.
- These items cannot be returned: [[non-returnable items, for example perishables or
  personalised products]].

# Damaged or wrong items

If an item arrives damaged or is not what you ordered, tell us within 48 hours of delivery with
a photo. We will replace it or refund it in full, including delivery charges.

# Refunds

- Once a return is received and checked, we refund to the original payment method within
  [[number]] working days.
- Cash-on-delivery orders are refunded to [[bank transfer or store credit]].
- Delivery charges are not refunded unless the item was damaged or wrong.

# Cancellations

You can cancel an order before it is dispatched from your account. Paid orders are refunded in
full.

# Contact

[[support email]], [[support phone]].
""",
    ),
    "shipping": (
        "Shipping policy",
        """# Where we deliver

We deliver to [[areas served, for example all of India]].

# Charges

[[delivery charges, for example free above ₹999, otherwise ₹49]].

# Delivery times

- Orders are dispatched within [[number]] working days.
- Delivery usually takes [[number]] to [[number]] working days after dispatch.

You receive tracking details when your order ships.

# Failed delivery

If a delivery fails, the courier will try again or contact you. Orders returned to us as
undeliverable are refunded, less delivery charges.

# Contact

[[support email]], [[support phone]].
""",
    ),
}
