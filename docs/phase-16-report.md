# Phase 16 report: production launch readiness

Status date: 2026-12-16. Scope as planned in [phase-16-plan.md](phase-16-plan.md), with the
owner's decisions of 2026-12-15: stay on the shared server and harden it, and publish the apps
with the owner's own Google Play account.

**Deployed to eco.atro.in on 2026-12-16** with the owner's approval, together with Template 9
(code `8ba6698`; rollback point `fe63173`; `.env` backup in `/opt/backups/`). See "Deployment"
below. The open launch items, with owners, are in [launch-checklist.md](launch-checklist.md).

## Verification

| Area | Result |
| --- | --- |
| Backend | **419 tests pass** on PostgreSQL 17 under RLS (26 new in this phase: key rotation 4, policies 5, images 8, operations 6, account deletion 3). ruff is clean, no migrations are missing, the OpenAPI export and the generated client are in sync, and `check --deploy` with production settings reports no issues. |
| Web | Typecheck, ESLint and unit tests are clean across the workspace (53 tests, 7 new: policy text 5, safe redirect 2). |
| End-to-end | The full Playwright suite passed **twice in a row**: 75/75 on the Phase 16 code (run 1), then 77/77 on both runs of 2026-12-16 (these also include the 2 Template 9 tests added after Phase 16). New in this phase: `phase16.spec.ts` (policies and account deletion). |
| Mobile | `dart format` (CI width) and `flutter analyze` are clean, with **57 unit and widget tests** (9 new: policies 4, image srcset 3, account deletion 2). Release app bundles of both apps build, target SDK 36, and are signed with the upload key; a white-label build (`-PappId`, `-PappLabel`) was checked in the merged manifest. |
| Security | Dependency audits, a live check of eco.atro.in and a code review: see [security-review-2026-12.md](security-review-2026-12.md). |

## Delivered

Commits on `main`: c6b9fa1, c2bc803, 25ef066, 9f7c2b5, dc93494, 0a418d3 and the report commit.

**1. Encryption key rotation** (c6b9fa1).
- Each encrypted secret (payment keys, seller bank numbers, MFA secrets, store SMTP passwords)
  can be read with the current key or with any of the old keys listed in
  `<NAME>_ENCRYPTION_OLD_KEYS`.
- `manage.py rotate_encryption_keys` re-encrypts every value with the current key. It works in
  batches and has a dry run.
- It stops, without writing, on a value that no key can read.
- The procedure is in [operations.md](operations.md).

**2. Store policies** (c2bc803).
- Terms, privacy, refund and shipping pages for each store, with Indian drafts to start from.
- Publishing is refused while `[[...]]` placeholders are left.
- The pages are served at `/policies/<kind>` and linked from the storefront footer, the checkout
  (consent line) and both apps.
- Editing is permission-controlled (`policies.policy.edit` and `publish`).

**3. Smaller image copies** (25ef066).
- Every uploaded image gets WebP copies 320, 640 and 1280 px wide, never upscaled. They are
  built by a Celery task after upload.
- `manage.py build_image_variants` backfills existing images.
- The storefront and the apps pick the right size through `srcset`.

**4. Operations** (9f7c2b5).
- `ops_check` (database, cache, workers' heartbeat, queue length).
- `send_ops_alert`.
- Scripts in `deploy/eco/ops/`:
  - nightly backup (database dump checked with `pg_restore --list`, media, secrets; 14-day
    retention; optional off-server copy with rclone);
  - restore drill into a scratch database;
  - health check every 5 minutes, which emails an alert and a "resolved" message.
- A staging stack (`deploy/eco/staging/`) and image tags for release and rollback.
- `attach_domain` for staging hosts.

**5. Google Play preparation and account deletion** (dc93494).
- Target SDK pinned to 36 (Play's requirement since 31 August 2026).
- White-label app id and name through Gradle properties.
- Release guide, listing text, data safety and App content answers in
  [play-store/](play-store/README.md), checked against the merged release manifests.
- **Account deletion** was added because Play requires it for apps with in-app sign-up.
  - A shopper deletes their account in the app or at `/account/delete` on the web, with their
    password.
  - Name, email, phone, password, MFA secrets, sessions, addresses, wishlist, cart, push tokens,
    preferences and reviews are removed. Orders stay for tax records, linked to the emptied
    account.
  - The same email can sign up again.

**6. Security review** (0a418d3).
- Django, DRF and Pillow upgraded for published advisories.
- Fixed an open redirect after sign-in (`?next=/\host`).
- HSTS and a narrow CSP on pages; HSTS `includeSubDomains` made opt-in because stores use their
  own domains.
- Decompression-bomb images are also refused in the upload service.
- Details and the areas found sound are in [security-review-2026-12.md](security-review-2026-12.md).

**7. Launch checklist** ([launch-checklist.md](launch-checklist.md)): 21 items, each with an owner
and how it is checked.

## Bugs found and fixed during this phase

- After a failed publish, a successful save still showed the old error, which hid "Policy
  saved."; each action now clears the others' errors.
- The image backfill rebuilt images narrower than 320 px on every run. An empty list was read as
  "not built"; now `null` means not built.
- Open redirect after sign-in in the storefront and admin (security review, finding 3).
- `access.spec.ts` was flaky once the staff list had more than one page (fixed at the end of
  Phase 11, confirmed in this phase's runs).

## Decisions

- **PgBouncer deferred.** With one shared server and a few workers, Django's persistent
  connections stay well under Postgres's limit. Revisit when the store moves to its own server or
  runs more than about 8 web and worker processes.
- **No full script CSP yet.** It needs per-request nonces through Next.js and testing against the
  Razorpay checkout. The narrow policy that was added cannot break anything.
- **Seller account closure** goes through the store (email), not the app: sellers cannot sign up
  in the seller app, so Play does not require in-app deletion there.

## Deployment (2026-12-16)

- Baseline of all 20 sites on the shared server before the change. Images were built in the capped
  `eco-builder`, which was stopped afterwards.
- `docker compose up -d`: the migrate job applied `accounts.0005`, `builder.0004` and
  `policies.0001`–`0002`, and added the Cozy Artisan template; the other 8 templates were kept.
- `build_image_variants`: built 1, failed 0.
- `/etc/eco-ops.env` and `/etc/cron.d/eco-commerce` installed; `OPS_ALERT_PREFIX=[eco.atro.in]`
  added to `.env`.
- First runs on the server:
  - `backup.sh`: database, files and secrets archive, checksums OK;
  - `restore-drill.sh`: passed (RLS, migrations and row counts match live);
  - `ops-check.sh`: no problems.
- After the change, all 20 sites returned the same codes as before (tezzev.com 200). The live store
  keeps its classic look, and the new security headers (CSP `frame-ancestors`/`object-src`/
  `base-uri`, HSTS one year) are served.
- Nothing else on the server was touched: no Caddy change and no restart of other projects.

## Known gaps (not marked as done)

- Backups stay on the server only: no off-server destination (`RCLONE_REMOTE`) is set yet.
- Staging is not set up. It needs its own approval because it adds a Caddy host.
- No load test has been done. It was planned for staging, which is not set up yet.
- The Play listing is not submitted. The owner needs the final app ids, Firebase Android apps for
  them, screenshots from real store data, and an internal test.
- Owner items: legal review of the policies, GST invoice sign-off, a live-mode payment test, an
  off-server backup destination and an external uptime monitor.
- The apps' minor dependency updates (go_router 18.2) are left for the next app release.
