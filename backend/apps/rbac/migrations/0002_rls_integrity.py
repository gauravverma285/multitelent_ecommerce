"""RLS + integrity triggers guaranteeing that platform and tenant RBAC never mix.

Django cannot express cross-table CHECK constraints or composite foreign keys,
so these BEFORE triggers verify that every grant / assignment links rows of the
same tenant and of a compatible level / principal type.
"""

from django.db import migrations

from core.db.rls import EnableTenantRLS

TRIGGERS = r"""
CREATE OR REPLACE FUNCTION rbac_check_role_permission() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  r_tenant uuid; r_found boolean; p_level text;
BEGIN
  SELECT tenant_id, true INTO r_tenant, r_found FROM rbac_role WHERE id = NEW.role_id;
  SELECT level INTO p_level FROM rbac_permission WHERE id = NEW.permission_id;
  IF NOT coalesce(r_found, false) OR p_level IS NULL THEN
    RAISE EXCEPTION 'rbac: role or permission not found' USING ERRCODE = '23514';
  END IF;
  IF NEW.tenant_id IS DISTINCT FROM r_tenant THEN
    RAISE EXCEPTION 'rbac: grant tenant does not match role tenant' USING ERRCODE = '23514';
  END IF;
  IF (r_tenant IS NULL AND p_level <> 'platform') OR (r_tenant IS NOT NULL AND p_level <> 'tenant') THEN
    RAISE EXCEPTION 'rbac: permission level does not match role level' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER rbac_role_permission_integrity BEFORE INSERT OR UPDATE ON rbac_role_permission
  FOR EACH ROW EXECUTE FUNCTION rbac_check_role_permission();

CREATE OR REPLACE FUNCTION rbac_check_user_role() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  r_tenant uuid; r_found boolean; u_tenant uuid; u_ptype text; u_found boolean;
BEGIN
  SELECT tenant_id, true INTO r_tenant, r_found FROM rbac_role WHERE id = NEW.role_id;
  SELECT tenant_id, principal_type, true INTO u_tenant, u_ptype, u_found
    FROM accounts_user WHERE id = NEW.user_id;
  IF NOT coalesce(r_found, false) OR NOT coalesce(u_found, false) THEN
    RAISE EXCEPTION 'rbac: role or user not found' USING ERRCODE = '23514';
  END IF;
  IF NEW.tenant_id IS DISTINCT FROM r_tenant OR NEW.tenant_id IS DISTINCT FROM u_tenant THEN
    RAISE EXCEPTION 'rbac: user, role and assignment tenants differ' USING ERRCODE = '23514';
  END IF;
  IF (r_tenant IS NULL AND u_ptype <> 'platform_staff')
     OR (r_tenant IS NOT NULL AND u_ptype NOT IN ('tenant_staff', 'seller')) THEN
    RAISE EXCEPTION 'rbac: principal type cannot hold this role' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER rbac_user_role_integrity BEFORE INSERT OR UPDATE ON rbac_user_role
  FOR EACH ROW EXECUTE FUNCTION rbac_check_user_role();
"""

DROP = """
DROP TRIGGER IF EXISTS rbac_role_permission_integrity ON rbac_role_permission;
DROP TRIGGER IF EXISTS rbac_user_role_integrity ON rbac_user_role;
DROP FUNCTION IF EXISTS rbac_check_role_permission();
DROP FUNCTION IF EXISTS rbac_check_user_role();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("rbac", "0001_initial"),
        ("accounts", "0002_rls"),
        ("core", "0001_rls_functions"),
    ]

    operations = [
        EnableTenantRLS("role", nullable=True),
        EnableTenantRLS("rolepermission", nullable=True),
        EnableTenantRLS("userrole", nullable=True),
        migrations.RunSQL(TRIGGERS, DROP),
    ]
