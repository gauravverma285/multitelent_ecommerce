"""RLS on the tax tables."""

from django.db import migrations

from core.db.rls import EnableTenantRLS


class Migration(migrations.Migration):
    dependencies = [
        ("tax", "0001_initial"),
        ("core", "0001_rls_functions"),
    ]

    operations = [EnableTenantRLS("taxsettings"), EnableTenantRLS("invoicesequence")]
