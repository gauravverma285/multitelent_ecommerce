"""Code-defined module catalog.

Only modules that exist (or whose gate must exist) are listed. Descriptions
state honestly when the functionality ships.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ModuleDef:
    code: str
    name: str
    description: str
    is_core: bool = False
    default_enabled: bool = False


MODULES: tuple[ModuleDef, ...] = (
    ModuleDef(
        "core",
        "Core platform",
        "Authentication, staff, roles and store settings.",
        is_core=True,
        default_enabled=True,
    ),
    ModuleDef(
        "builder",
        "Store builder",
        "Pages, sections, theme and templates for the storefront.",
        is_core=True,
        default_enabled=True,
    ),
    ModuleDef(
        "catalog",
        "Catalog",
        "Categories, attributes, products, variants and bundles.",
        is_core=True,
        default_enabled=True,
    ),
    ModuleDef(
        "inventory",
        "Inventory",
        "Locations, stock levels, transfers, counts, suppliers and purchase orders.",
        is_core=True,
        default_enabled=True,
    ),
    ModuleDef(
        "orders",
        "Orders and payments",
        "Cart, checkout, Razorpay and cash on delivery, orders, shipments, returns and reviews.",
        is_core=True,
        default_enabled=True,
    ),
    ModuleDef(
        "multivendor",
        "Multi-vendor marketplace",
        "Seller onboarding, commissions and payouts. Functionality ships in Phase 9; "
        "never enabled automatically.",
    ),
    ModuleDef(
        "pos",
        "Point of sale",
        "Sell in your shop from the admin: barcode / SKU lookup, cash, UPI or card, receipts. "
        "Stock is taken from the shop location.",
    ),
    ModuleDef(
        "webhooks",
        "Webhooks",
        "Send order, refund, product and low-stock events to your own systems (signed HTTPS "
        "calls with retries and a delivery log).",
    ),
    ModuleDef(
        "couriers",
        "Couriers",
        "Connect your Shiprocket or Delhivery account (and let sellers connect theirs): live "
        "rates, booking from the order page, pickups, labels and tracking, failed deliveries and "
        "returned parcels, and optional courier rates at checkout.",
    ),
    ModuleDef(
        "whatsapp",
        "WhatsApp",
        "Send order updates (confirmed, shipped, out for delivery, delivered, failed delivery, "
        "refund) on WhatsApp from your own WhatsApp Business number, with templates Meta "
        "approved, to customers who opt in at checkout or in their account.",
    ),
    ModuleDef(
        "public_api",
        "Public API",
        "Let your own systems read and update products, stock, orders and customers with API "
        "keys you create and limit (scopes). Refunds and payments are not available through it.",
    ),
    ModuleDef(
        "loyalty",
        "Loyalty points",
        "Customers earn points on delivered orders (added after the return window) and spend "
        "them as a discount at checkout. Earn rate, bonuses, value, limits and expiry are yours.",
    ),
    ModuleDef(
        "gift_cards",
        "Gift cards",
        "Issue or sell gift cards with a secret code, emailed now or on a date, and take them as "
        "payment at checkout. Each card has a balance, a history and an expiry.",
    ),
    ModuleDef(
        "referrals",
        "Referrals",
        "Customers share a code or link; friends get a welcome reward and the customer is "
        "rewarded after the friend's first order passes its return window. Fraud limits included.",
    ),
    ModuleDef(
        "campaigns",
        "Marketing audience",
        "Ask customers for consent to offers by email and WhatsApp, keep the record of every "
        "choice, and build segments of customers by what they bought, spent and where they live.",
    ),
    ModuleDef(
        "comparison",
        "Product comparison",
        "Shoppers pick up to 4 products and see them side by side: price, rating, stock and "
        "every specification, with the differences highlighted. On the website and in the app.",
    ),
    ModuleDef(
        "ai",
        "AI assistant",
        "Draft product descriptions and SEO text from your product details. Staff review every "
        "suggestion; nothing is published automatically.",
    ),
)
