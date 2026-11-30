"""RLS on every orders table plus cross-tenant reference triggers."""

from django.db import migrations

from core.db.rls import EnableTenantRLS

O = ("order_id", "orders_order")
REFERENCES = [
    ("orders_cart", [("customer_id", "accounts_user")]),
    ("orders_cart_line", [("cart_id", "orders_cart"), ("variant_id", "catalog_product_variant")]),
    ("orders_order", [("customer_id", "accounts_user")]),
    ("orders_order_line", [O, ("product_id", "catalog_product"), ("variant_id", "catalog_product_variant")]),
    ("orders_order_event", [O]),
    ("orders_shipment", [O]),
    ("orders_shipment_line", [("shipment_id", "orders_shipment"), ("order_line_id", "orders_order_line")]),
    ("orders_return_request", [O]),
    ("orders_return_line", [("return_request_id", "orders_return_request"),
                            ("order_line_id", "orders_order_line")]),
    ("orders_review", [("product_id", "catalog_product"), ("customer_id", "accounts_user")]),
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
        ("orders", "0001_initial"),
        ("catalog", "0002_rls_integrity"),
        ("core", "0001_rls_functions"),
    ]

    operations = [
        *(EnableTenantRLS(m) for m in (
            "checkoutsettings", "cart", "cartline", "order", "orderline", "orderevent", "shipment",
            "shipmentline", "returnrequest", "returnline", "review",
        )),
        migrations.RunSQL(_forward(), _reverse()),
    ]
