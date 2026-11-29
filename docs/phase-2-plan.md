# Phase 2 plan — Super Admin and tenant management

Status: complete (2026-11-30) — see [phase-2-report.md](phase-2-report.md). Decided autonomously per owner instruction.

## Scope

| Area | Backend | Console UI (Super Admin) | Tenant Admin |
| --- | --- | --- | --- |
| Tenants | List/search/filter, create (with owner), detail, edit profile, activate / suspend / deactivate (with reason, audited) | Tenants list, create form, detail page with actions | — |
| Domains | Add custom domain → DNS TXT challenge (`_commerce-verify.<domain>`), verify, set primary, remove | Domain panel on tenant detail | — |
| Plans | Plan catalog: price, interval, trial days, limits (staff, products, storage), included modules | Plans list + editor | — |
| Subscriptions | One current subscription per tenant; assign/change plan, trial, cancel; entitlement checks (modules allowed by plan) | Subscription panel on tenant detail | View current plan and limits |
| Modules | Global module catalog view; tenant enablement constrained by plan | Module catalog | Enable/disable allowed modules |
| Platform settings | Typed key/value settings registry | Settings page | — |
| Announcements | Audience (all tenants / plan), severity, schedule window, publish | Announcements list + editor | Active announcements banner |
| Support | Tickets (tenant-raised), threaded messages, status/priority, internal notes (platform only) | Ticket queue + thread | Create/list/reply own tickets |
| Analytics / usage | Platform KPIs (tenants by status, growth, users by type, subscriptions by plan); per-tenant usage vs plan limits | Overview dashboard, usage on tenant detail | — |
| Audit | Platform audit browser (filters); tenant-scoped audit list | Audit log page | Audit log page |
| Security | TOTP MFA for platform staff (enrolment, verify at login, recovery codes); enforcement flag | MFA login step + enrolment in account | — |

Out of scope (later phases): payment collection for subscriptions (Phase 8 gateway work), global
templates (Phase 4 builder), on-demand TLS issuance automation (server deployment, needs approval).

## Design notes

- New apps: `subscriptions` (Plan, Subscription), `platform_ops` (PlatformSetting, Announcement),
  `support` (Ticket, TicketMessage). Tenant-owned rows use `TenantOwnedModel` + RLS; platform
  services read them through explicit `rls_bypass()`.
- Platform endpoints live under `/api/v1/platform/...`, guarded by `HasPermission("platform.*")`.
- Every state change is audited (platform-level entry, plus tenant-level entry where relevant).
- MFA: login returns `mfa_required` (or `mfa_enrollment_required` when enforcement is on) with a
  short-lived signed `mfa_token`; access/refresh tokens are issued only after a valid TOTP or
  recovery code. TOTP secrets are encrypted at rest (Fernet, `MFA_ENCRYPTION_KEY`).

## Acceptance

Backend tests for every endpoint including isolation (tenant staff cannot reach platform APIs,
tenants cannot see each other's tickets/subscriptions), console and tenant-admin screens built and
type-checked, Playwright coverage for the main console flows, CI green.
