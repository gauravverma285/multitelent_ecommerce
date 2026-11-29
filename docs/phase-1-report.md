# Phase 1 report — Foundation, authentication and tenant isolation

Status date: 2026-11-30.

## Verification status

| Area | Verified on the development machine | Not yet verified |
| --- | --- | --- |
| Backend | **107/107 tests pass on PostgreSQL 17** as a non-superuser, non-BYPASSRLS role (isolation, RLS, auth flows, tenancy, RBAC, audit, management commands); coverage 93.9% (gate 85%); `manage.py check` clean; migrations complete; ruff clean; OpenAPI export passes `--validate --fail-on-warn` | — |
| Web | Typecheck, ESLint, 13 Vitest tests, production builds; **13/13 Playwright end-to-end tests against the live stack**, repeated runs (console, store admin, customer register → verify email → sign in, cross-store isolation) | — |
| Mobile | `flutter analyze` clean; 18 unit/widget tests; **3/3 live integration tests on a physical Android 14 phone** against the running backend (branding, register → account → sign out → sign in with secure token storage, server error display) | iOS not built (no macOS) |
| CI | **Green on GitHub Actions** (first run on `57510d5`): backend, API contract, web, mobile and Docker image builds pass | The e2e job fails on the CI runner (passes locally 13/13); made **non-blocking** by owner decision, cause not investigated |
| Docker | Dockerfiles, Compose, Nginx written | **By decision, Docker is used only on servers and in CI** (2026-11-30). Images are built by the CI `docker` job; `docker-compose.yml` gets its first run on a server |

**Phase 1 is complete** (2026-11-30). Known, accepted gap: the Playwright job is non-blocking in
CI. Docker images are built by CI; `docker-compose.yml` gets its first full run on a server.

## Delivered

### Backend (`backend/`)
- Split settings (base/dev/test/prod), env-only secrets, structured JSON logging with
  `request_id`/`tenant_id`/`user_id`, request-ID middleware, uniform error envelope, health
  (`/healthz`) and readiness (`/readyz`) probes.
- **Tenant isolation** (ADR 0001, 0003): Host-based resolution with Redis caching and immediate
  invalidation on tenant/domain change; execution contexts mirrored into transaction-local
  Postgres settings; fail-closed managers; `CrossTenantWriteError` on foreign writes; FORCEd RLS on
  all 8 tenant-scoped tables; tenant-namespaced cache keys; `TenantTask` for Celery; tenant-prefixed
  storage paths; inactive/pending tenants blocked (`403 tenant_unavailable`).
- **Authentication** (ADR 0002): platform / tenant-staff / customer realms; RS256 JWT with `kid`;
  refresh-token rotation with reuse detection; immediate revocation; cookie + CSRF for browsers,
  bearer for mobile; lockout and throttles; customer registration, email verification and
  password reset (tokens generated inside the Celery task, never in the broker); staff/platform
  password change, logout, logout-all.
- **RBAC foundation** (ADR 0004): code-defined permission catalog with sync; tenant Owner and
  Platform Owner system roles; `HasPermission`; permission caching with version invalidation;
  DB triggers preventing platform/tenant mixing and cross-tenant assignments.
- **Feature modules:** catalog + per-tenant enablement, `RequiresModule`; `multivendor` off by
  default.
- **Audit log:** append-only (trigger), tenant-scoped; records auth and tenant events.
- Commands: `create_tenant`, `create_platform_admin`, `generate_jwt_keys`, `sync_catalogs`,
  `seed_dev` (DEBUG only).
- OpenAPI per namespace at `/api/schema/{platform,admin,store}` and Swagger at `/api/docs/...`
  (enabled only when `API_DOCS_ENABLED`).

### Web (`web/`)
- Shared `@platform/ui` (Button, Input, Label, Card, Alert, FormField, tokens),
  `@platform/api-client` (HTTP layer with CSRF + single-flight refresh, Orval-generated hooks and
  Zod schemas from the committed OpenAPI documents).
- Admin app: host-based routing via Next 16 `proxy.ts` into the console / tenant surfaces (direct
  access to internal segments is 404); login, session gate, dashboard (permissions, modules),
  account (change password, sign out everywhere).
- Storefront: server-side bootstrap with the visitor's Host, safe tenant branding (hex-only CSS
  variables), register, sign-in, email verification, forgot/reset password, account.

### Mobile (`mobile/`)
- `commerce_core`: build-time tenant config, Dio client, Keychain/Keystore token storage,
  single-flight refresh interceptor, repositories, tenant theme, bootstrap gate, session controller.
- Customer app: branded home, sign-in, registration, account, sign-out.
- Seller app: branded scaffold. It intentionally offers **no** sign-in: seller accounts and the
  `/api/v1/seller` endpoints ship in Phase 9.

### Infra & docs
- Single-host Docker Compose stack for servers (Postgres with role bootstrap, Redis, SeaweedFS S3,
  Mailpit, migrate job run as the schema owner, API, worker, beat, admin, storefront, Nginx).
  Local development runs without Docker.
- Multi-stage non-root Dockerfiles; Nginx host routing; GitHub Actions CI (no deploy).
- ADRs 0001–0004, README.

## Deviations from the approved plan (with reasons)

| Plan | Implemented | Why |
| --- | --- | --- |
| Separate `BYPASSRLS` DB role for platform code | One runtime role + transaction-local `app.rls_bypass` flag | Keeps platform and tenant work in one transaction (and makes Django test transactions work). Same injection resistance as the tenant setting itself. ADR 0003. |
| citext for emails | Lower-cased emails + DB CHECK constraint | Avoids an extension dependency; same guarantees. |
| `djangorestframework-simplejwt` | PyJWT + own session model | Rotation, reuse detection, realm audiences and tenant binding needed a custom session layer anyway. |
| Separate `packages/auth` (web) | Folded into `@platform/api-client/http` | The only shared auth logic is HTTP-level (CSRF, refresh). |
| Generated Dart API client, freezed models | Hand-written models in `commerce_core` | No Java toolchain for openapi-generator here; the Phase 1 surface is small. Revisit when the API grows. |
| `PermissionsMixin` / Django groups | Not used | Dynamic RBAC replaces them; Django admin is not mounted. |
| Local Docker Compose dev stack | Native local development; Docker on servers/CI only | Owner decision (2026-11-30); local disk space. |
| MinIO for S3 | SeaweedFS 4.55 (in Compose) | MinIO no longer publishes public container images. |
| TypeScript 7 / ESLint 10 (latest) | TypeScript 5.9.3 / ESLint 9.39 | `eslint-config-next` 16 plugins do not support ESLint 10; TS 7 tooling compatibility not yet proven. |

## Deferred (not implemented in Phase 1)

- Platform-staff MFA (TOTP); custom-domain DNS verification and on-demand TLS; tenant management
  API/UI; subscriptions → Phase 2.
- Custom role CRUD, staff invitations, permission overrides, data-scope queryset filtering → Phase 3.
- Seller principal onboarding and endpoints → Phase 9. Push notifications (FCM) → with mobile
  notification work.
- Production Nginx/TLS config and deployment manifests → never without explicit approval.

## Open items before Phase 1 sign-off

1. ~~Run the backend suite against PostgreSQL~~ — done (107 passed).
2. ~~Live run of the sign-in flows~~ — done; Playwright suite in `web/e2e` (13 passed).
3. ~~Flutter app on a real device~~ — done; `integration_test/` (3 passed on Android 14).
4. ~~Management-command tests, Mailpit support for e2e, e2e job in CI~~ — done.
5. ~~Local Docker run~~ — dropped by decision; Docker runs on servers/CI only.
6. ~~Push to a remote and get a green CI run~~ — done; all blocking jobs pass.
7. Open (accepted): investigate why Playwright fails on the CI runner, then make the job blocking
   again.

## Bugs found by the live run (fixed)

- Admin dashboard at `/admin` returned 404: the proxy matcher did not cover the basePath root.
- Storefront header still showed the customer after sign-out (`queryClient.clear()` does not
  notify mounted components; now `resetQueries()`).
- File email backend lost the Windows drive letter from `EMAIL_URL`; added `EMAIL_FILE_PATH`.
- Test settings read the developer's `backend/.env` (a dev-only flag broke a security test);
  tests now skip `.env` entirely.
- Compose: containers would have read the bind-mounted `backend/.env`, and the non-root API user
  could not read the root-owned JWT key; both fixed.
- `dart format .` crashed on Android build output; CI now formats source directories only.
