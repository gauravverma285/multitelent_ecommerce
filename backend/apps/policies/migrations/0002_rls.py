"""RLS on the store policy table."""

from django.db import migrations

from core.db.rls import EnableTenantRLS


class Migration(migrations.Migration):
    dependencies = [
        ("policies", "0001_initial"),
        ("core", "0001_rls_functions"),
    ]

    operations = [EnableTenantRLS("storepolicy")]
