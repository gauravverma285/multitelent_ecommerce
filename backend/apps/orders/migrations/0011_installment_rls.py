"""RLS on the installment table, and same-tenant checks on its references."""

from django.db import migrations

from core.db.rls import EnableTenantRLS

FORWARD = (
    "CREATE TRIGGER orders_installment_same_tenant BEFORE INSERT OR UPDATE ON orders_installment "
    "FOR EACH ROW EXECUTE FUNCTION catalog_same_tenant("
    "'order_id', 'orders_order', 'payment_id', 'payments_payment');"
)
REVERSE = "DROP TRIGGER IF EXISTS orders_installment_same_tenant ON orders_installment;"


class Migration(migrations.Migration):
    dependencies = [
        ("orders", "0010_partial_payments"),
        ("payments", "0004_manual_orders"),
        ("core", "0001_rls_functions"),
    ]

    operations = [
        EnableTenantRLS("orderinstallment"),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
