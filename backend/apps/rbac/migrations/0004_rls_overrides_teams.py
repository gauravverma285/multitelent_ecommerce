"""RLS for overrides and teams, plus integrity triggers (same tenant, same level)."""

from django.db import migrations

from core.db.rls import EnableTenantRLS

TRIGGERS = r"""
CREATE OR REPLACE FUNCTION rbac_check_override() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  u_tenant uuid; u_ptype text; u_found boolean; p_level text;
BEGIN
  SELECT tenant_id, principal_type, true INTO u_tenant, u_ptype, u_found
    FROM accounts_user WHERE id = NEW.user_id;
  SELECT level INTO p_level FROM rbac_permission WHERE id = NEW.permission_id;
  IF NOT coalesce(u_found, false) OR p_level IS NULL THEN
    RAISE EXCEPTION 'rbac: user or permission not found' USING ERRCODE = '23514';
  END IF;
  IF NEW.tenant_id IS DISTINCT FROM u_tenant THEN
    RAISE EXCEPTION 'rbac: override tenant does not match user tenant' USING ERRCODE = '23514';
  END IF;
  IF (u_tenant IS NULL AND p_level <> 'platform') OR (u_tenant IS NOT NULL AND p_level <> 'tenant') THEN
    RAISE EXCEPTION 'rbac: permission level does not match user' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER rbac_override_integrity BEFORE INSERT OR UPDATE ON rbac_user_permission_override
  FOR EACH ROW EXECUTE FUNCTION rbac_check_override();

CREATE OR REPLACE FUNCTION rbac_check_team_membership() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  t_tenant uuid; t_found boolean; u_tenant uuid; u_found boolean;
BEGIN
  SELECT tenant_id, true INTO t_tenant, t_found FROM rbac_team WHERE id = NEW.team_id;
  SELECT tenant_id, true INTO u_tenant, u_found FROM accounts_user WHERE id = NEW.user_id;
  IF NOT coalesce(t_found, false) OR NOT coalesce(u_found, false) THEN
    RAISE EXCEPTION 'rbac: team or user not found' USING ERRCODE = '23514';
  END IF;
  IF NEW.tenant_id IS DISTINCT FROM t_tenant OR NEW.tenant_id IS DISTINCT FROM u_tenant THEN
    RAISE EXCEPTION 'rbac: team, user and membership tenants differ' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER rbac_team_membership_integrity BEFORE INSERT OR UPDATE ON rbac_team_membership
  FOR EACH ROW EXECUTE FUNCTION rbac_check_team_membership();
"""

DROP = """
DROP TRIGGER IF EXISTS rbac_override_integrity ON rbac_user_permission_override;
DROP TRIGGER IF EXISTS rbac_team_membership_integrity ON rbac_team_membership;
DROP FUNCTION IF EXISTS rbac_check_override();
DROP FUNCTION IF EXISTS rbac_check_team_membership();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("rbac", "0003_team_teammembership_team_members_and_more"),
        ("core", "0001_rls_functions"),
    ]

    operations = [
        EnableTenantRLS("userpermissionoverride", nullable=True),
        EnableTenantRLS("team", nullable=True),
        EnableTenantRLS("teammembership", nullable=True),
        migrations.RunSQL(TRIGGERS, DROP),
    ]
