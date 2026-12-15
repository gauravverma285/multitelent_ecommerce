"""RLS on the push notification tables."""

from django.db import migrations

from core.db.rls import EnableTenantRLS


class Migration(migrations.Migration):
    dependencies = [("notifications", "0003_push")]

    operations = [
        EnableTenantRLS("devicetoken"),
        EnableTenantRLS("notificationpreference"),
        EnableTenantRLS("pushlog"),
    ]
