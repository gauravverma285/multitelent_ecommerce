from django.db import migrations

from core.db.rls import EnableTenantRLS


class Migration(migrations.Migration):
    dependencies = [("accounts", "0003_user_mfa_enabled_at_user_mfa_pending_secret_and_more"), ("core", "0001_rls_functions")]

    operations = [EnableTenantRLS("mfarecoverycode", nullable=True)]
