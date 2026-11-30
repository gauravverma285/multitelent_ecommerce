"""RLS on marketplace tables plus cross-tenant reference triggers (including the seller links
added to catalog products and order lines)."""

from django.db import migrations

from core.db.rls import EnableTenantRLS

SELLER = ("seller_id", "marketplace_seller")
REFERENCES = [
    ("marketplace_seller", [("user_id", "accounts_user"), ("location_id", "inventory_location")]),
    ("marketplace_commission_rule", [("product_id", "catalog_product"), SELLER, ("category_id", "catalog_category")]),
    ("marketplace_seller_order", [("order_id", "orders_order"), SELLER, ("shipment_id", "orders_shipment")]),
    ("marketplace_ledger_entry", [SELLER, ("seller_order_id", "marketplace_seller_order")]),
    ("marketplace_payout", [SELLER]),
    ("marketplace_seller_review", [("seller_order_id", "marketplace_seller_order"), SELLER,
                                   ("customer_id", "accounts_user")]),
]
# Separate trigger names on tables that already have a *_same_tenant trigger.
EXTRA = [("catalog_product", "catalog_product_seller_same_tenant"),
         ("orders_order_line", "orders_order_line_seller_same_tenant")]


def _forward() -> str:
    out = []
    for table, refs in REFERENCES:
        args = ", ".join(f"'{c}', '{t}'" for c, t in refs)
        out.append(f"CREATE TRIGGER {table}_same_tenant BEFORE INSERT OR UPDATE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION catalog_same_tenant({args});")
    for table, name in EXTRA:
        out.append(f"CREATE TRIGGER {name} BEFORE INSERT OR UPDATE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION catalog_same_tenant('seller_id', 'marketplace_seller');")
    return "\n".join(out)


def _reverse() -> str:
    out = [f"DROP TRIGGER IF EXISTS {t}_same_tenant ON {t};" for t, _ in REFERENCES]
    out += [f"DROP TRIGGER IF EXISTS {n} ON {t};" for t, n in EXTRA]
    return "\n".join(out)


class Migration(migrations.Migration):
    dependencies = [
        ("marketplace", "0001_initial"),
        ("catalog", "0004_product_seller"),
        ("orders", "0003_orderline_commission_amount_and_more"),
        ("inventory", "0003_reservation_returned_quantity_and_more"),
        ("core", "0001_rls_functions"),
    ]

    operations = [
        *(EnableTenantRLS(m) for m in (
            "marketplacesettings", "seller", "commissionrule", "sellerorder", "ledgerentry", "payout",
            "sellerreview", "shippingzone",
        )),
        migrations.RunSQL(_forward(), _reverse()),
    ]
