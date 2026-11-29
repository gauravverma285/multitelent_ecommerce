# ADR 0004 — Dynamic RBAC and feature modules

- Status: accepted (Phase 1 foundation; management UI and data-scope filtering in Phase 3)

## RBAC

- **Permission catalog in code.** Apps declare permissions in `<app>/rbac_permissions.py` as
  `{module}.{resource}.{action}` with action ∈ view, create, edit, delete, approve, export, import,
  publish, refund, manage_settings. `sync_catalogs` (also run on `post_migrate`) upserts them;
  removed permissions are deactivated, never deleted.
- **Levels never mix.** Each permission is `platform` or `tenant`. Platform roles
  (`tenant IS NULL`) may only hold platform permissions and be assigned to platform staff; tenant
  roles only tenant permissions and tenant staff/sellers. Enforced in `rbac.services` *and* by DB
  triggers; the permission selector also filters by level.
- **No hardcoded business roles.** The only seeded roles are the system roles *Owner* (per tenant)
  and *Platform Owner*; they always hold every active permission of their level so a new store is
  never locked out. All other roles are tenant-defined (Phase 3 UI).
- **Grants carry a data scope** (`own` < `assigned` < `team` < `all`); when several roles grant the
  same permission the widest wins. Scope-aware queryset filtering lands with the first scoped
  resources in Phase 3.
- **Checks:** `HasPermission("staff.user.edit")` DRF permission class (unknown codes fail at import
  time). Effective permissions are cached per (tenant, user, token_version, rbac_version); any role
  or grant change bumps the tenant's `rbac_version`.
- Planned (Phase 3): per-user permission overrides (grant/deny, deny wins), teams/assignments.

## Feature modules

- `modules.Module` is a code-synced catalog; `TenantModule` stores per-tenant enablement + JSON
  config. Core modules are always on. `multivendor` exists in the catalog and is **never enabled
  automatically**.
- `RequiresModule("multivendor")` gates endpoints; it runs before permission checks.
- Phase 2 adds subscription plans that decide which modules a tenant may enable.
