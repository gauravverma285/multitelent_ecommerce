from django.db import migrations

from core.db.rls import EnableTenantRLS

TRIGGERS = """
CREATE TRIGGER customers_address_same_tenant BEFORE INSERT OR UPDATE ON customers_address
  FOR EACH ROW EXECUTE FUNCTION catalog_same_tenant('customer_id', 'accounts_user');
CREATE TRIGGER customers_wishlist_item_same_tenant BEFORE INSERT OR UPDATE
  ON customers_wishlist_item FOR EACH ROW
  EXECUTE FUNCTION catalog_same_tenant('customer_id', 'accounts_user', 'product_id', 'catalog_product');
"""
DROP = """
DROP TRIGGER IF EXISTS customers_address_same_tenant ON customers_address;
DROP TRIGGER IF EXISTS customers_wishlist_item_same_tenant ON customers_wishlist_item;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("customers", "0001_initial"),
        ("catalog", "0002_rls_integrity"),
        ("core", "0001_rls_functions"),
    ]

    operations = [
        EnableTenantRLS("address"),
        EnableTenantRLS("wishlistitem"),
        migrations.RunSQL(TRIGGERS, DROP),
    ]
