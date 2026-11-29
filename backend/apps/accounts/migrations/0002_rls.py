from django.db import migrations

from core.db.rls import EnableTenantRLS


class Migration(migrations.Migration):
    dependencies = [("accounts", "0001_initial"), ("core", "0001_rls_functions")]

    operations = [
        EnableTenantRLS("user", nullable=True),
        EnableTenantRLS("authsession", nullable=True),
        EnableTenantRLS("onetimetoken", nullable=True),
    ]
