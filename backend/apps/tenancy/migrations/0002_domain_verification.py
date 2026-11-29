from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("tenancy", "0001_initial")]

    operations = [
        migrations.RenameField("tenantdomain", "verification_token_hash", "verification_token"),
        migrations.AddField(
            "tenantdomain", "last_checked_at", models.DateTimeField(blank=True, null=True)
        ),
    ]
