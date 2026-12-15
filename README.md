# Commerce Platform — Multi-Tenant E-Commerce SaaS

Django REST API · Next.js admin + storefront · Flutter customer + seller apps · PostgreSQL (RLS) ·
Redis · Celery.

**Current status: all ten roadmap phases complete (Phase 10: marketing, analytics, POS, AI and production optimisation).** Known gaps are listed at the end of each report. Reports:
[Phase 1](docs/phase-1-report.md) · [Phase 2](docs/phase-2-report.md) ·
[Phase 3](docs/phase-3-report.md) · [Phase 4](docs/phase-4-report.md) ·
[Phase 5](docs/phase-5-report.md) · [Phase 6](docs/phase-6-report.md) ·
[Phase 7](docs/phase-7-report.md) · [Phase 8](docs/phase-8-report.md) ·
[Phase 9](docs/phase-9-report.md) · [Phase 10](docs/phase-10-report.md). Operations runbook: [docs/operations.md](docs/operations.md). Planned next phases (11–16): [docs/roadmap-next.md](docs/roadmap-next.md).

## Repository layout

```
backend/            Django + DRF API (only backend)
  config/           settings (base/dev/test/prod), urls, celery
  core/             shared kernel: tenant context, fail-closed managers, RLS ops, cache, tasks
  apps/             tenancy, accounts, rbac, modules, audit, notifications,
                    subscriptions, platform_ops (settings, announcements), support
  tests/            isolation, RLS, auth-flow, tenancy, RBAC suites
web/                pnpm + Turborepo workspace
  apps/admin        Super Admin (console host) + Tenant Admin (tenant host /admin)
  apps/storefront   Tenant storefront
  packages/ui       shadcn/ui-style components + design tokens
  packages/api-client  OpenAPI documents + Orval-generated TanStack Query hooks and Zod schemas
mobile/             Dart pub workspace
  packages/commerce_core  API client, secure tokens, refresh, tenant config, theming
  apps/customer_app, apps/seller_app
infra/              Dockerfiles, Nginx, Postgres role bootstrap
docs/adr/           Architecture decision records
```

## How tenants are addressed

| URL                                   | Served by                 |
| ------------------------------------- | ------------------------- |
| `console.<root>/admin`                | Super Admin console       |
| `<slug>.<root>` / verified custom domain | Storefront             |
| `<slug>.<root>/admin`                 | Tenant Admin              |
| `<any of the above>/api/v1/...`       | Django API                |

The backend derives the tenant **only** from the Host header (see
[ADR 0001](docs/adr/0001-multi-tenancy-model.md)).

## Local development (no Docker)

Local development runs natively; Docker is used only on servers and in CI (see below).

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), PostgreSQL 17, Node 22+ with
`corepack enable`, Flutter 3.47+. Redis is optional locally (`USE_LOCMEM_CACHE=true`,
`CELERY_EAGER=true` in `backend/.env`; then run Django with `--noreload`, because the reloader
would start a second process with its own in-memory cache).

Use `127.0.0.1` rather than `localhost` in database URLs on Windows: `localhost` may resolve to
IPv6 (`::1`), which can use a different `pg_hba.conf` rule.

1. **Database roles** (as a Postgres superuser, once):

   ```sh
   psql -U postgres -h localhost -v migrator_password=commerce -v app_password=commerce \
        -f infra/postgres/roles.sql
   # test role: NOT superuser, NOT BYPASSRLS, may create the test database
   psql -U postgres -h localhost -c "CREATE ROLE commerce LOGIN PASSWORD 'commerce' NOSUPERUSER NOBYPASSRLS CREATEDB;"
   ```

2. **Backend**

   ```sh
   cd backend
   uv sync
   cp .env.example .env
   uv run python manage.py generate_jwt_keys
   DATABASE_URL=postgres://commerce_migrator:commerce@localhost:5432/commerce uv run python manage.py migrate
   uv run python manage.py seed_dev
   uv run python manage.py runserver
   uv run pytest            # uses postgres://commerce:commerce@localhost:5432/commerce
   ```

3. **Web** (proxies `/api` to Django; backend `.env` must set `TRUST_X_FORWARDED_HOST=true`)

   ```sh
   cd web && pnpm install
   DEV_API_ORIGIN=http://127.0.0.1:8000 pnpm --filter @platform/storefront dev   # http://demo.localhost:3000
   DEV_API_ORIGIN=http://127.0.0.1:8000 pnpm --filter @platform/admin dev        # http://demo.localhost:3001/admin
   ```

4. **Mobile**

   ```sh
   cd mobile && flutter pub get
   cd apps/customer_app
   # Android emulator (reaches the PC at 10.0.2.2):
   flutter run --dart-define-from-file=tenants/demo.json
   # USB phone: forward the phone's port 8000 to the PC, then
   adb reverse tcp:8000 tcp:8000
   flutter run -d <device-id> --dart-define-from-file=tenants/device.json
   # Live on-device integration test (backend must be running and seeded):
   flutter test integration_test -d <device-id> --dart-define-from-file=tenants/device.json
   ```

   Debug builds allow plain HTTP to the local backend; release builds are HTTPS-only.

   **Release APKs.** Signing uses `android/key.properties` in each app (git-ignored; it points at a
   keystore kept outside the repo). Without it, release builds fall back to the debug key. Back up
   the keystore and its passwords: the Play Store only accepts updates signed with the same key.

   ```sh
   # Production (HTTPS only), e.g. for https://demo.example.com:
   flutter build apk --release --dart-define=TENANT_HOST=demo.example.com
   # Local test APK: plain HTTP to a dev backend, separate app id (".local"), "(local)" label:
   flutter build apk --release --dart-define-from-file=tenants/device.json -PlocalCleartext=true
   ```

   **Push notifications (optional).** Both apps use one Firebase project for the platform. Without
   its values push is off and everything else works.

   - Apps: put the Firebase values in `tenants/firebase.json` in each app (git-ignored; values
     from that app's `google-services.json`, which itself stays out of the project) and pass it as
     a second define file:

     ```json
     { "FIREBASE_PROJECT_ID": "...", "FIREBASE_SENDER_ID": "...",
       "FIREBASE_APP_ID": "1:...:android:...", "FIREBASE_API_KEY": "AIza..." }
     ```

     ```sh
     flutter run -d <device-id> --dart-define-from-file=tenants/device.json --dart-define-from-file=tenants/firebase.json
     ```

     `FIREBASE_APP_ID` differs per app: customer and seller each have their own Android app in the
     Firebase project. Push needs the plain package names; the `.local` test builds are not
     registered in Firebase.
   - Server: `FCM_CREDENTIALS_FILE` in `backend/.env` points at the service-account JSON, kept
     outside the repo.

5. **Marketplace (optional, off by default)**

   A store runs a marketplace only when its plan includes the `multivendor` module, the owner
   enables the module (Admin → Modules) **and** switches the marketplace on (Admin → Marketplace).
   Sellers apply at `/sell` on the storefront; once approved they get an email to set a password
   and sign in with the seller app (`mobile/apps/seller_app`, same `tenants/*.json` files).

6. **Point of sale and AI assistant (optional modules, off by default)**

   Enable `pos` or `ai` under Admin → Modules (the plan must include them). The AI assistant also
   needs `ANTHROPIC_API_KEY` in `backend/.env`; without it the product editor says it is not set
   up and no calls are made.

## Docker (servers and CI only)

Docker is not required for development. The images are built and checked in CI
(`docker` job in `.github/workflows/ci.yml`) and are meant to run on servers:

| File | Purpose |
| --- | --- |
| `infra/docker/backend.Dockerfile` | API / Celery image (`prod` target: gunicorn + uvicorn, non-root) |
| `infra/docker/web.Dockerfile` | Next.js images (`--build-arg APP=admin` or `storefront`, standalone, non-root) |
| `docker-compose.yml` | Full-stack reference for a single host (Postgres, Redis, SeaweedFS, Mailpit, migrate, API, workers, web, Nginx) |
| `infra/nginx/dev.conf` | Host-based routing (console / tenant / custom domains → API, admin, storefront) |

`docker-compose.yml` has **not yet been run end to end**; it gets its first run on a server.
Production deployment configuration (TLS, managed Postgres/Redis/S3, secrets) is deliberately not
part of Phase 1 and is never applied without explicit approval.

## Quality gates

| Area    | Commands                                                                    |
| ------- | --------------------------------------------------------------------------- |
| Backend | `uv run ruff check . && uv run ruff format --check . && uv run pytest --cov` |
| Web     | `pnpm typecheck && pnpm lint && pnpm test && pnpm build`                    |
| Mobile  | `flutter analyze` and `flutter test` in each package/app                    |
| E2E     | Running stack + `cd web/e2e && pnpm e2e` (see [web/e2e/README.md](web/e2e/README.md)) |
| Contract | `sh backend/scripts/export_openapi.sh && pnpm --filter @platform/api-client generate` (CI fails on drift) |

CI (`.github/workflows/ci.yml`) runs all of the above plus Docker image builds. **It never
deploys.**

## Rules that keep tenants isolated

1. Tenant-owned models extend `core.models.TenantOwnedModel` (or `TenantOptionalModel`) and enable
   RLS in their migration with `core.db.rls.EnableTenantRLS` — a test fails otherwise.
2. Never accept `tenant`/`tenant_id` from a request body; it comes from the resolved host.
3. Cross-tenant code must enter `rls_bypass()` explicitly and live in platform services.
4. Cache keys via `core.cache` helpers; files via `core.storage.tenant_upload_path`.
5. Background work via `core.tasks.TenantTask` with a `tenant_id` kwarg.
6. API views derive from the realm base views in `apps/accounts/api/base.py`.
