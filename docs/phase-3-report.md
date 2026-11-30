# Phase 3 report — Dynamic RBAC and staff management

Status date: 2026-11-30. Scope as planned in [phase-3-plan.md](phase-3-plan.md).

## Verification

| Area | Result |
| --- | --- |
| Backend | **167 tests pass** on PostgreSQL 17 under RLS (22 new for Phase 3, written as attacks on each rule), coverage 94.6%; ruff clean; OpenAPI strict export passes |
| Web | Typecheck, ESLint, unit tests, production builds |
| End-to-end | **26/26 Playwright tests pass, twice in a row** (13 Phase 1 + 8 Phase 2 + 5 Phase 3) |

## Delivered

**Store admin** — Staff (invite, list with search, detail), Roles (permission matrix grouped by
module, data scope per permission), Teams, per-person permission exceptions (grant / deny),
disable / re-enable, remove, resend invitation; navigation shows only what the user may use.

**Console** — Platform staff and platform roles with the same screens; invitations and password
resets for platform staff link to the console. Forgot-password on both sign-in pages.

**Backend**
- `apps/rbac/governance.py` enforces the rules; `apps/rbac/api.py` binds one implementation to
  `/api/v1/admin` and `/api/v1/platform`.
- `UserPermissionOverride` (deny wins) and `Team` / `TeamMembership`, with RLS and DB triggers
  that keep overrides and memberships within one tenant and permission level.
- `scope_queryset()` implements own / assigned / team / all; the staff list is the first consumer.
- Plan `max_staff` enforced on invitation.

## Security rules and their tests

| Rule | Tests |
| --- | --- |
| No privilege escalation (permissions and data scopes) | role create, scope widening, role assignment, grant overrides |
| System roles immutable; last active owner protected | edit/delete Owner, disable/remove/strip last owner |
| No self-administration | own roles, overrides, status, removal |
| Immediate effect | deny override, grant override, disable revokes sessions |
| Tenant isolation | other tenant's staff and roles return 404; DB rejects cross-tenant override |

## Found and fixed during Phase 3

- Partial role updates crashed when a grant omitted `data_scope` (DRF does not apply defaults on
  partial updates); now defaults to `all`.
- Console had no reset-password page although platform invitations link to it; added (with
  forgot-password) for both surfaces.
- E2E suites tripped the production rate limits (sign-in 20/min, password/registration 10/hour
  per IP). Limits are unchanged in production; local dev and the CI e2e job raise them via
  `THROTTLE_AUTH_*` environment variables.

## Known gaps

- Data scopes `assigned` apply once resources with assignees exist (orders, Phase 8).
- Plan limits on products/storage arrive with those resources (Phase 5+).
- Playwright in CI remains non-blocking (Phase 1 decision).
