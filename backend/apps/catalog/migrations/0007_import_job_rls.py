"""RLS on the product import jobs table."""

from django.db import migrations

from core.db.rls import EnableTenantRLS


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0006_import_job"),
        ("core", "0001_rls_functions"),
    ]

    operations = [EnableTenantRLS("importjob")]
