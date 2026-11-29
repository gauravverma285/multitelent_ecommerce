"""PostgreSQL Row Level Security helpers for migrations.

The policy functions (``app_current_tenant()``, ``app_platform_context()``,
``app_rls_bypass()``) are created by ``core/migrations/0001``. They read the
transaction-local settings written by ``core.tenant_context``.

``app_current_tenant()`` is STABLE so the planner evaluates it once per query
and the ``tenant_id`` index stays usable.
"""

from __future__ import annotations

from django.db import migrations

POLICY_NAME = "tenant_isolation"

FUNCTIONS_SQL = r"""
CREATE OR REPLACE FUNCTION app_current_tenant() RETURNS uuid
LANGUAGE sql STABLE PARALLEL SAFE AS $$
  SELECT CASE
    WHEN current_setting('app.tenant_id', true) ~
         '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    THEN current_setting('app.tenant_id', true)::uuid
  END
$$;

CREATE OR REPLACE FUNCTION app_platform_context() RETURNS boolean
LANGUAGE sql STABLE PARALLEL SAFE AS $$
  SELECT coalesce(current_setting('app.platform', true), '') = 'on'
$$;

CREATE OR REPLACE FUNCTION app_rls_bypass() RETURNS boolean
LANGUAGE sql STABLE PARALLEL SAFE AS $$
  SELECT coalesce(current_setting('app.rls_bypass', true), '') = 'on'
$$;
"""

DROP_FUNCTIONS_SQL = """
DROP FUNCTION IF EXISTS app_current_tenant();
DROP FUNCTION IF EXISTS app_platform_context();
DROP FUNCTION IF EXISTS app_rls_bypass();
"""


def policy_expression(*, nullable: bool, column: str = "tenant_id") -> str:
    expr = f"({column} = app_current_tenant() OR app_rls_bypass()"
    if nullable:
        expr += f" OR ({column} IS NULL AND app_platform_context())"
    return expr + ")"


def enable_rls_sql(table: str, *, nullable: bool) -> str:
    expr = policy_expression(nullable=nullable)
    return (
        f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY;\n'
        f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY;\n'
        f'DROP POLICY IF EXISTS {POLICY_NAME} ON "{table}";\n'
        f'CREATE POLICY {POLICY_NAME} ON "{table}" USING {expr} WITH CHECK {expr};'
    )


def disable_rls_sql(table: str) -> str:
    return (
        f'DROP POLICY IF EXISTS {POLICY_NAME} ON "{table}";\n'
        f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY;\n'
        f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY;'
    )


class EnableTenantRLS(migrations.operations.base.Operation):
    """Enable + FORCE RLS on a model's table with the standard tenant policy."""

    reversible = True
    reduces_to_sql = True

    def __init__(self, model_name: str, nullable: bool = False) -> None:
        self.model_name = model_name
        self.nullable = nullable

    def state_forwards(self, app_label, state):  # type: ignore[no-untyped-def]
        pass

    def _table(self, app_label, state):  # type: ignore[no-untyped-def]
        model = state.apps.get_model(app_label, self.model_name)
        return model._meta.db_table

    def database_forwards(self, app_label, schema_editor, from_state, to_state):  # type: ignore[no-untyped-def]
        if schema_editor.connection.vendor != "postgresql":
            return
        schema_editor.execute(
            enable_rls_sql(self._table(app_label, to_state), nullable=self.nullable)
        )

    def database_backwards(self, app_label, schema_editor, from_state, to_state):  # type: ignore[no-untyped-def]
        if schema_editor.connection.vendor != "postgresql":
            return
        schema_editor.execute(disable_rls_sql(self._table(app_label, from_state)))

    def describe(self) -> str:
        return f"Enable tenant RLS on {self.model_name}"

    def deconstruct(self):  # type: ignore[no-untyped-def]
        return (
            self.__class__.__qualname__,
            [self.model_name],
            {"nullable": self.nullable} if self.nullable else {},
        )
