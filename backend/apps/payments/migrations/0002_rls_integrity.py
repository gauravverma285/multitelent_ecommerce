"""RLS on payment tables plus cross-tenant reference triggers."""

from django.db import migrations

from core.db.rls import EnableTenantRLS

SQL = """
CREATE TRIGGER payments_payment_same_tenant BEFORE INSERT OR UPDATE ON payments_payment
  FOR EACH ROW EXECUTE FUNCTION catalog_same_tenant('order_id', 'orders_order');
CREATE TRIGGER payments_refund_same_tenant BEFORE INSERT OR UPDATE ON payments_refund
  FOR EACH ROW EXECUTE FUNCTION catalog_same_tenant('payment_id', 'payments_payment');
"""
DROP = """
DROP TRIGGER IF EXISTS payments_payment_same_tenant ON payments_payment;
DROP TRIGGER IF EXISTS payments_refund_same_tenant ON payments_refund;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0001_initial"),
        ("orders", "0002_rls_integrity"),
        ("core", "0001_rls_functions"),
    ]

    operations = [
        *(EnableTenantRLS(m) for m in ("paymentsettings", "payment", "refund", "webhookevent")),
        migrations.RunSQL(SQL, DROP),
    ]
