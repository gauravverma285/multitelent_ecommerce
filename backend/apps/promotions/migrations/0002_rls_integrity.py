"""RLS on promotions tables plus cross-tenant reference triggers.

Target ids in a coupon (``category_ids``, ``product_ids``, ``seller_ids``, ``customer_ids``) are
validated against the current store by the service layer; unknown ids simply never match."""

from django.db import migrations

from core.db.rls import EnableTenantRLS

REFERENCES = [
    ("promotions_coupon_redemption", [("coupon_id", "promotions_coupon"),
                                      ("order_id", "orders_order"),
                                      ("customer_id", "accounts_user")]),
    ("promotions_cart_reminder", [("cart_id", "orders_cart")]),
    ("promotions_opt_out", [("customer_id", "accounts_user")]),
]


def _forward() -> str:
    out = []
    for table, refs in REFERENCES:
        args = ", ".join(f"'{c}', '{t}'" for c, t in refs)
        out.append(f"CREATE TRIGGER {table}_same_tenant BEFORE INSERT OR UPDATE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION catalog_same_tenant({args});")
    return "\n".join(out)


def _reverse() -> str:
    return "\n".join(f"DROP TRIGGER IF EXISTS {t}_same_tenant ON {t};" for t, _ in REFERENCES)


class Migration(migrations.Migration):
    dependencies = [
        ("promotions", "0001_initial"),
        ("core", "0001_rls_functions"),
        ("catalog", "0004_product_seller"),
    ]

    operations = [
        *(EnableTenantRLS(m) for m in (
            "coupon", "couponredemption", "marketingsettings", "cartreminder", "marketingoptout",
        )),
        migrations.RunSQL(_forward(), _reverse()),
    ]
