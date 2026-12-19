"""Copy the newsletter subscribers in as email opt-ins and the cart-reminder opt-outs as email
opt-outs (source "import"), keeping their dates so the latest choice still wins."""

from django.db import migrations

COPY = """
SET LOCAL app.rls_bypass = 'on';
INSERT INTO marketing_consent
    (id, created_at, updated_at, tenant_id, channel, address, customer_id, granted, source,
     ip_address, user_agent)
SELECT gen_random_uuid(), n.created_at, n.created_at, n.tenant_id, 'email', lower(n.email),
       (SELECT u.id FROM accounts_user u
         WHERE u.tenant_id = n.tenant_id AND u.principal_type = 'customer'
           AND u.email = lower(n.email) LIMIT 1),
       true, 'import', NULL, ''
  FROM builder_newsletter_subscription n;
INSERT INTO marketing_consent
    (id, created_at, updated_at, tenant_id, channel, address, customer_id, granted, source,
     ip_address, user_agent)
SELECT gen_random_uuid(), o.created_at, o.created_at, o.tenant_id, 'email', lower(u.email),
       u.id, false, 'import', NULL, ''
  FROM promotions_opt_out o JOIN accounts_user u ON u.id = o.customer_id;
SET LOCAL app.rls_bypass = 'off';
"""

UNDO = """
SET LOCAL app.rls_bypass = 'on';
DELETE FROM marketing_consent WHERE source = 'import';
SET LOCAL app.rls_bypass = 'off';
"""


class Migration(migrations.Migration):
    dependencies = [
        ("campaigns", "0001_initial"),
        ("builder", "0004_media_variants"),
        ("promotions", "0002_rls_integrity"),
    ]

    operations = [migrations.RunSQL(COPY, UNDO)]
