# Phase 2 report — Super Admin and tenant management

Status date: 2026-11-30. Scope as planned in [phase-2-plan.md](phase-2-plan.md).

## Verification

| Area | Result |
| --- | --- |
| Backend | **145 tests pass** on PostgreSQL 17 under RLS (38 new for Phase 2), coverage 95.0%; ruff clean; migrations complete; OpenAPI export passes `--validate --fail-on-warn` |
| Web | Typecheck, ESLint, 15 unit tests, production builds of admin and storefront |
| End-to-end | **21/21 Playwright tests pass, twice in a row**, against Django + Postgres (13 Phase 1 + 8 new console flows) |
| CI | Runs on push (see GitHub Actions) |

## Delivered

**Super Admin console** (`console.<root>/admin`)
- Overview: stores by status, new stores (30 days), MRR by currency, users by type, subscriptions
  by plan, open tickets.
- Stores: search / status filter / paging; create store (owner invited by email to set their own
  password; optional plan with trial); detail page with profile, activate / suspend / deactivate
  (reason audited, effective immediately), subscription assign / change / cancel, usage vs plan
  limits, custom domains (DNS TXT verification, make primary, remove).
- Plans: price, interval, trial, limits (staff, products, storage), included modules.
- Announcements: severity, audience (all stores or selected plans), schedule window, draft /
  publish / unpublish.
- Support: queue with status filter; ticket thread with public replies and internal notes; status
  and priority.
- Audit log: filter by action (prefix `auth.*`) and store; cursor paging.
- Settings: typed platform settings (name, support email, default trial days, MFA requirement).
- Account: two-step sign-in (authenticator app) with recovery codes.

**Store admin** (`<store>/admin`)
- Plan & usage, Modules (enable only what the plan includes; downgrades switch modules off),
  Support tickets, Audit log, platform announcements banner, forgot / reset password (also used by
  invited owners).

**Backend**
- New apps: `subscriptions`, `platform_ops`, `support`; RLS on every new tenant-owned table
  (subscriptions, tickets, messages, MFA recovery codes).
- Platform APIs under `/api/v1/platform/...`, each action bound to a permission; cross-tenant reads
  only via `CrossTenantMixin` ([ADR 0005](adr/0005-platform-cross-tenant-access-and-mfa.md)).
- New permissions: `platform.tenant.*`, `platform.plan.*`, `platform.subscription.*`,
  `platform.announcement.*`, `platform.support.*`, `platform.audit.view`,
  `platform.analytics.view`, `platform.setting.manage_settings`, `platform.module.view`;
  store: `tenant.subscription.view`, `tenant.module.*`, `support.ticket.*`, `audit.log.view`.

## Bugs found and fixed during Phase 2

- Recovery codes were never shown after enabling MFA from the account page (the session refresh
  swapped the panel). Codes now stay on screen until the user confirms they saved them.
- Support reply box could wipe text typed right after sending (cleared only after the thread
  reloaded). It now clears as soon as the message is sent.
- Docker backend image stopped building: production settings now require `MFA_ENCRYPTION_KEY`,
  and the image build runs `collectstatic` with production settings. The build step now passes
  placeholders (not baked into the image). Found by the CI `docker` job.
- OpenAPI: list-returning detail actions were documented as paginated; ticket messages were
  untyped; enum name collision. Fixed so generated clients match the API.

## Deviations and known gaps

| Item | Status |
| --- | --- |
| Payment collection for subscriptions | Not in Phase 2 by plan; subscriptions are managed by platform staff. Gateway work is Phase 8. |
| Custom domain TLS / routing | Verification ships; certificate issuance and routing are server-side and need deployment approval. |
| Global templates | Phase 4 (page builder), as planned. |
| Platform staff management UI | Platform staff are created with `create_platform_admin`; staff/role UI is Phase 3. |
| Plan limits enforcement | Limits are stored and reported (usage vs limit); blocking on limits arrives with the resources they limit (staff in Phase 3, products in Phase 5). |
| Playwright in CI | Still non-blocking (Phase 1 decision); passes locally. |
| MFA first enrolment | Trust on first use when MFA is mandatory (ADR 0005). |
