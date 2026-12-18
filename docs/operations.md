# Operations runbook

For whoever runs the platform in production. Nothing here has been deployed yet: production
deployment needs the owner's approval. Commands assume the Docker images in `infra/docker`.

## Services

| Service | Image / command | Scale | Notes |
| --- | --- | --- | --- |
| API | `backend` image, `gunicorn -c gunicorn.conf.py` | 2+ containers | Stateless. `WEB_CONCURRENCY` workers each (default 2 x CPU + 1, max 8). |
| Celery worker | `celery -A config worker` | 1+ | Emails, PDFs, reminders. Idempotent tasks. |
| Celery beat | `celery -A config beat` | **exactly 1** | Scheduled jobs (below). Two beats would double-send reminders. |
| Admin / storefront | `web` image (Next.js standalone) | 2+ each | Stateless. |
| Nginx | `infra/nginx/prod.conf` (template) | 2+ | TLS, gzip, rate limits on sign-in, immutable asset caching. |
| PostgreSQL 17 | managed service recommended | primary + replica | Row-level security is FORCEd. The app connects as a non-owner role. |
| Redis | managed service | 1 (+ replica) | Cache, sessions revocation, Celery broker. |
| Object storage | S3-compatible | n/a | Product media, page-builder images, downloadable files. |

Scheduled jobs (Celery beat): publish scheduled pages (1 min), release expired stock holds
(1 min), cancel unpaid online orders (1 min), abandoned-cart reminders (15 min, only for stores
that enabled them), low-stock digest (06:00 UTC).

## Configuration

All secrets come from the environment (see `backend/.env.example`). Production refuses to start
without `DJANGO_SECRET_KEY`, `MFA_ENCRYPTION_KEY` and `PAYMENT_ENCRYPTION_KEY`, and refuses
`PAYMENTS_SIMULATOR=true` or `TRUST_X_FORWARDED_HOST=true`. Optional:

- `ANTHROPIC_API_KEY`: turns the AI assistant on for stores whose plan includes it and that
  enabled the module. `AI_DAILY_LIMIT` caps requests per store per day (default 100).
- `SENTRY_DSN`: error reporting (no personal data is sent).
- `DB_CONN_MAX_AGE` (default 0): keep it at 0. Persistent connections leak under ASGI workers
  (one per thread) and exhausted PostgreSQL during testing. Use PgBouncer for pooling.

Before each release: `python manage.py check --deploy` must report no issues (deliberate
exceptions are documented in `config/settings/prod.py`).

## Releases and migrations

1. Build images in CI (all six jobs green).
2. Run migrations **once**, before switching traffic, with the migrator role:
   `DATABASE_URL=<migrator url> python manage.py migrate`. Migrations only add columns or tables
   with defaults, so the running version keeps working during the rollout.
3. Roll the API, workers, beat and web containers. `/healthz` (process up) and `/readyz`
   (database and cache reachable) gate the load balancer.
4. Smoke test: storefront home, a product page, admin sign-in, `GET /api/v1/store/bootstrap`.

Rollback: redeploy the previous images. Do not reverse migrations in production. Fix forward
instead, because reversing can drop data.

## Backups and restore

On the shared server (eco.atro.in) backups are host cron jobs; see `deploy/eco/README.md`,
"Backups and monitoring":

- **Nightly:** database dump, media and private files, and a secrets archive, kept 14 days in
  `/opt/backups/eco` (root-only), with an optional off-server copy through `rclone`. A backup
  kept only on the same server does not survive losing that server: configure the off-server
  copy.
- **Restore drill:** `deploy/eco/ops/restore-drill.sh` restores the newest dump into a scratch
  database, checks it and drops it. Run it before launch, then monthly. It checks that RLS
  survived the restore; this query must return no rows:
  `SELECT relname FROM pg_class WHERE relname LIKE ANY (ARRAY['orders_%','catalog_%','promotions_%']) AND relkind = 'r' AND NOT (relrowsecurity AND relforcerowsecurity);`
- **Restoring for real** (data loss): stop the app containers
  (`docker compose stop backend worker beat`), restore with
  `docker exec -i eco-postgres pg_restore -U postgres -d commerce --clean --if-exists < eco-db-<time>.dump`,
  unpack `eco-files-<time>.tgz` into the `eco_media` / `eco_private` volumes, then
  `docker compose up -d`. Keys come from `eco-secrets-<time>.tgz`: data encrypted with lost
  keys cannot be recovered.
- **On a managed database** (a later move): use its point-in-time recovery (keep at least 14
  days) as well as the nightly dump.
- **Redis** holds no data that cannot be rebuilt (cache, revocation lists with short TTLs). Losing
  it signs nobody out wrongly, but session revocations younger than the access-token lifetime
  (10 min) may be forgotten.

## Monitoring

`deploy/eco/ops/ops-check.sh` runs every 5 minutes and emails the platform owners when a check
fails (and when it recovers): containers, HTTPS health through Caddy, certificate expiry,
database, cache, Celery heartbeat (a beat task every minute) and queue length, disk use and
backups. `manage.py ops_check` runs the application part on its own. Sentry is optional
(`SENTRY_DSN`).

## Keys

| Key | Rotation |
| --- | --- |
| JWT signing key | Supported. Generate a new key (`manage.py generate_jwt_keys`) with a new `JWT_SIGNING_KEY_ID`. Keep the old public key in `JWT_VERIFICATION_KEYS` for at least the access-token lifetime, then remove it. |
| `DJANGO_SECRET_KEY` | Rotating it invalidates signed links (unsubscribe links, pending one-time tokens). Plan for it. If `GIFT_CARD_CODE_KEY` is not set, gift card codes are found with this key too: set `GIFT_CARD_CODE_KEY` to the **old** secret key first, or every issued gift card stops working. |
| `GIFT_CARD_CODE_KEY` | Not rotatable. Gift cards are found by an HMAC of their code keyed with it (or with `DJANGO_SECRET_KEY` when it is empty). Changing it makes every issued card unfindable. |
| `PAYMENT_ENCRYPTION_KEY`, `MFA_ENCRYPTION_KEY`, `EMAIL_ENCRYPTION_KEY` | Supported (see below). These Fernet keys encrypt stored Razorpay secrets, seller bank account numbers, gift card codes (kept only to email them), MFA secrets and stores' SMTP passwords. Losing a key makes that data unreadable, so back them up with the other secrets. |
| `ANTHROPIC_API_KEY` | Replace it in the environment and restart the API. Nothing is stored. |

**Rotating an encryption key** (`PAYMENT`, `MFA` or `EMAIL`):

1. Generate a key:
   `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
2. In the environment, set it as `<NAME>_ENCRYPTION_KEY` and move the previous key to
   `<NAME>_ENCRYPTION_OLD_KEYS` (comma separated). Restart the API and workers. New values are
   encrypted with the new key; old values still decrypt.
3. Run `python manage.py rotate_encryption_keys --dry-run`, then without `--dry-run`. It
   re-encrypts every stored value in all stores and prints counts only. If it reports unreadable
   values, a key that encrypted them is missing from `_OLD_KEYS`; nothing was overwritten.
4. Remove the old key from `<NAME>_ENCRYPTION_OLD_KEYS` and restart.

## Images

Uploaded images get smaller WebP copies (320, 640 and 1280 px wide, never upscaled), made by the
Celery worker after the upload. Storefront and apps pick a size with `srcset`. Images uploaded
before Phase 16 need a one-time backfill (safe to repeat; existing copies are skipped):

```sh
python manage.py build_image_variants            # every store
python manage.py build_image_variants --store shop
```

## Capacity and performance

- **Query budgets:** `tests/test_phase10_query_budgets.py` pins the SQL count of the hottest
  endpoints and fails on N+1 regressions. Current counts: catalog list 17, product page 19,
  cart 23, order lists 13.
- **Load test:** `python scripts/loadtest.py --base https://<host> --host <store host>
  --concurrency 16 --seconds 60` (read-only). Run it against staging, never against a store you
  do not operate.
- **Local baseline** (Windows laptop, `manage.py runserver`, DEBUG on, single process; *not*
  representative of production):

  | Run | Throughput | Bootstrap p50 | Catalog list p50 | Product page p50 |
  | --- | --- | --- | --- | --- |
  | 1 worker | 5.3 req/s | 88 ms | 241 ms | 251 ms |
  | 8 workers | 18.4 req/s, 0 errors | 253 ms | 584 ms | 560 ms |

  Re-measure on staging with the production images (gunicorn + uvicorn workers, DEBUG off,
  Redis) before setting service-level objectives.
- **Connections:** connections are opened per request and closed afterwards
  (`DB_CONN_MAX_AGE=0`), so concurrent requests, not workers, set the connection count. Put
  PgBouncer in transaction-pooling mode in front of PostgreSQL in production. The RLS tenant
  setting is transaction-local, so it is safe with transaction pooling.

## Incidents

- **A store reports someone else's data:** treat it as a security incident. Suspend the affected
  store (console), export the audit log, and check `tests/test_isolation_*` against production
  settings. RLS is the last line of defence, so verify the request's Host resolution first.
- **Payment webhook failures:** webhooks are idempotent per event id. Re-deliver them from the
  Razorpay dashboard after fixing the cause.
- **Reminder emails sent twice:** check that only one Celery beat is running.
