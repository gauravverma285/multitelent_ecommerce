"""Database-level tenant isolation (independent of the ORM layer)."""

from __future__ import annotations

import pytest
from django.db import DatabaseError, connection, transaction

from apps.modules.models import Module
from core.models import tenant_scoped_models
from core.tenant_context import no_context, platform_context, rls_bypass, tenant_context

pytestmark = pytest.mark.django_db


def _count(sql: str, params: list | None = None) -> int:
    with connection.cursor() as cursor:
        cursor.execute(sql, params or [])
        return int(cursor.fetchone()[0])


def test_every_tenant_scoped_model_has_forced_rls_and_policy() -> None:
    models = tenant_scoped_models()
    assert len(models) >= 7, "Expected Phase 1 tenant-scoped models to be discovered."
    for model in models:
        table = model._meta.db_table
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = %s",
                [table],
            )
            enabled, forced = cursor.fetchone()
            cursor.execute(
                "SELECT count(*) FROM pg_policies WHERE tablename = %s AND policyname = %s",
                [table, "tenant_isolation"],
            )
            policies = cursor.fetchone()[0]
        assert enabled and forced, f"RLS not enabled+forced on {table}"
        assert policies == 1, f"tenant_isolation policy missing on {table}"


def test_no_context_sees_no_rows(tenant_a, tenant_b, platform_admin) -> None:
    with no_context():
        assert _count("SELECT count(*) FROM accounts_user") == 0
        assert _count("SELECT count(*) FROM modules_tenant_module") == 0
        assert _count("SELECT count(*) FROM rbac_role") == 0


def test_tenant_context_sees_only_own_rows(tenant_a, tenant_b, platform_admin) -> None:
    with tenant_context(tenant_a.tenant):
        rows = _count(
            "SELECT count(*) FROM accounts_user WHERE tenant_id IS DISTINCT FROM %s",
            [tenant_a.tenant.pk],
        )
        assert rows == 0
        assert _count("SELECT count(*) FROM accounts_user") == 1  # only the owner
        assert (
            _count(
                "SELECT count(*) FROM modules_tenant_module WHERE tenant_id = %s",
                [tenant_b.tenant.pk],
            )
            == 0
        )


def test_platform_context_sees_only_platform_rows(tenant_a, platform_admin) -> None:
    with platform_context():
        assert _count("SELECT count(*) FROM accounts_user WHERE tenant_id IS NOT NULL") == 0
        assert _count("SELECT count(*) FROM accounts_user") == 1
        assert _count("SELECT count(*) FROM modules_tenant_module") == 0


def test_bypass_sees_everything(tenant_a, tenant_b, platform_admin) -> None:
    with rls_bypass():
        assert _count("SELECT count(*) FROM accounts_user") == 3


def test_cannot_insert_row_for_another_tenant(tenant_a, tenant_b) -> None:
    with rls_bypass():
        module_id = Module.objects.get(code="multivendor").pk
    with tenant_context(tenant_a.tenant), pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO modules_tenant_module "
                "(id, tenant_id, module_id, enabled, config, created_at, updated_at) "
                "VALUES (gen_random_uuid(), %s, %s, true, '{}', now(), now())",
                [tenant_b.tenant.pk, module_id],
            )


def test_cannot_move_row_to_another_tenant(tenant_a, tenant_b) -> None:
    with tenant_context(tenant_a.tenant), pytest.raises(DatabaseError), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("UPDATE modules_tenant_module SET tenant_id = %s", [tenant_b.tenant.pk])


def test_cannot_update_other_tenants_rows(tenant_a, tenant_b) -> None:
    with tenant_context(tenant_a.tenant), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE accounts_user SET first_name = 'x' WHERE tenant_id = %s",
            [tenant_b.tenant.pk],
        )
        assert cursor.rowcount == 0


def test_forged_setting_value_is_ignored(tenant_a) -> None:
    """A non-UUID tenant setting must not match anything (fail closed)."""
    with no_context(), connection.cursor() as cursor:
        cursor.execute("SELECT set_config('app.tenant_id', 'not-a-uuid'' OR 1=1', true)")
        cursor.execute("SELECT count(*) FROM accounts_user")
        assert cursor.fetchone()[0] == 0


def test_nested_context_restores_outer_settings(tenant_a, tenant_b) -> None:
    with tenant_context(tenant_a.tenant):
        with tenant_context(tenant_b.tenant):
            inner = _count(
                "SELECT count(*) FROM accounts_user WHERE tenant_id = %s", [tenant_b.tenant.pk]
            )
        outer = _count(
            "SELECT count(*) FROM accounts_user WHERE tenant_id = %s", [tenant_a.tenant.pk]
        )
        leaked = _count(
            "SELECT count(*) FROM accounts_user WHERE tenant_id = %s", [tenant_b.tenant.pk]
        )
    assert (inner, outer, leaked) == (1, 1, 0)
