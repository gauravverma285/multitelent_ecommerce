# ADR 0003 — PostgreSQL Row Level Security via transaction-local settings

- Status: accepted (Phase 1). Supersedes the planning-stage idea of a separate `BYPASSRLS` role.

## Decision

- Every tenant-scoped table has RLS **enabled and FORCED** (so the table owner is also subject to
  it) with one policy, `tenant_isolation`, created by `core.db.rls.EnableTenantRLS`:

  ```sql
  USING / WITH CHECK (
    tenant_id = app_current_tenant()
    OR app_rls_bypass()
    OR (tenant_id IS NULL AND app_platform_context())   -- nullable-tenant tables only
  )
  ```

- `app_current_tenant()` returns the uuid in the transaction-local setting `app.tenant_id` only if
  it is a well-formed uuid (anything else, e.g. an injected string, yields `NULL` → no rows). It is
  `STABLE`, so it is evaluated once per statement and the `tenant_id` index remains usable.
- `core.tenant_context` writes `app.tenant_id`, `app.platform`, `app.rls_bypass` with
  `set_config(..., is_local => true)` inside a transaction. Each request therefore runs in one
  transaction; settings can never leak to the next user of a pooled connection. Nested contexts
  restore the outer settings explicitly.
- With no context, `app_current_tenant()` is `NULL` → tenant tables return **zero rows** and
  inserts fail (fail-closed).
- Database roles: `commerce_migrator` owns the schema and runs migrations; `commerce_app` (runtime)
  has DML only. Neither is superuser and neither has `BYPASSRLS`. The test suite asserts it is not
  running as such a role, otherwise RLS tests would be meaningless.

## Why not a separate `BYPASSRLS` role for platform code

A second database connection breaks transactional consistency (and Django's test transactions)
between platform and tenant work in one request. An attacker able to inject SQL could set
`app.tenant_id` just as easily as `app.rls_bypass`, so a session flag is not materially weaker
than the tenant setting RLS already relies on. The bypass flag is only set by
`core.tenant_context.rls_bypass()`, which is confined to platform services, catalog sync and
maintenance code.

## Cross-table integrity

Django has no composite foreign keys. Where a link must stay within one tenant and level (RBAC
grants and assignments), BEFORE INSERT/UPDATE triggers enforce it (see `rbac/0002`). The audit log
is made append-only by a trigger that rejects UPDATE and DELETE.
