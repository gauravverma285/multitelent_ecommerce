# Phase 3 plan — Dynamic RBAC and staff management

Status: complete (2026-11-30) — see [phase-3-report.md](phase-3-report.md). Decided autonomously per owner instruction.

## Scope

| Area | Store admin | Super Admin console |
| --- | --- | --- |
| Permission catalog | Browse tenant permissions grouped by module | Browse platform permissions |
| Roles | Create / edit / delete custom roles; per-permission data scope (own / assigned / team / all) | Same for platform roles |
| Staff | Invite by email (set-password link), list, edit profile, disable / re-enable, remove, assign roles; plan `max_staff` enforced | Invite platform staff, disable, assign platform roles |
| Overrides | Per-user grant / deny of individual permissions (deny wins) | Same |
| Teams | Teams and membership (basis of the `team` data scope) | — |
| Data scopes | `scope_queryset()` helper used by resource endpoints (staff list is the first consumer) | — |

## Security rules

1. **No privilege escalation.** A user can only grant permissions they hold themselves, with a
   data scope no wider than their own (applies to role edits, role assignment and overrides).
2. **Owner protection.** System roles (Owner / Platform Owner) cannot be edited or deleted; the
   last active holder of a system role cannot lose it, be disabled or removed.
3. **No self-lockout.** Users cannot disable or remove themselves, or remove their own role-admin
   permission.
4. **Immediate effect.** Every RBAC change bumps the tenant's RBAC version; disabling a user
   revokes all their sessions.
5. Platform and tenant permissions never mix (existing DB triggers + level checks).
6. Every change is audited.

## Acceptance

Backend tests for each rule above (including escalation attempts and cross-tenant attempts),
store-admin and console screens, Playwright flows (invite staff → accept → limited access;
custom role; override deny), CI green.
