# ADR 0001 — Shared-schema multi-tenancy, tenant resolved from the Host header

- Status: accepted (Phase 1)

## Context

The platform serves many independent stores from one deployment. Each tenant must never see
another tenant's data. Tenants are reached via `{slug}.<platform domain>` or a verified custom
domain.

## Decision

1. **One PostgreSQL database, shared schema.** Every tenant-owned table has a non-null
   `tenant_id` (`core.models.TenantOwnedModel`). Tables whose rows may belong to a tenant **or**
   the platform use a nullable `tenant_id` (`TenantOptionalModel`; `NULL` = platform row).
2. **The tenant is always derived from the Host header** by `core.middleware.tenant`. The host
   must equal a configured console host or a *verified* `TenantDomain` row; anything else is
   `404 unknown_host`. Client-supplied tenant ids/headers are ignored. Every client — storefront,
   admin, Flutter apps — calls `/api` on the tenant's own host.
3. **Every unit of work runs in exactly one execution context** (`core.tenant_context`):
   `TENANT`, `PLATFORM`, `BYPASS` or `NONE`. Requests enter it in the middleware, Celery tasks via
   `core.tasks.TenantTask`, commands explicitly.
4. **Defense in depth** — the ORM and the database each enforce isolation independently:
   - Default managers filter by the current tenant; executing a tenant query without a context
     raises (`TenantContextError`). Saving a row for another tenant raises
     (`CrossTenantWriteError`).
   - PostgreSQL Row Level Security (ADR 0003).
   - Access tokens carry `tid` and are rejected on any other tenant's host (ADR 0002).
   - Cache keys are namespaced `t:{tenant_id}:…` / `p:…` (`core.cache`); a test forbids
     hand-written literal keys in apps.
   - Object storage keys are prefixed `tenants/{tenant_id}/` (`core.storage`).
5. `Tenant` and `TenantDomain` are platform tables read *before* a context exists; they are not
   RLS-protected and are only written by platform services.

## Consequences

- No per-tenant schemas or databases to migrate; cross-tenant analytics stays possible from
  explicit platform (`BYPASS`) code.
- Every new tenant-owned model must extend `TenantOwnedModel` and enable RLS in its migration.
  `tests/test_isolation_rls.py` fails if a tenant-scoped model lacks a forced policy.
- Custom-domain verification and on-demand TLS ship in Phase 2; until then only platform
  subdomains are created as verified.
