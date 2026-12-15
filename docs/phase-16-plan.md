# Phase 16 plan — Production launch

Status: **in progress** (started 2026-12-15). Source: [roadmap-next.md](roadmap-next.md) § Phase 16.

## Owner decisions (2026-12-15)

- **Hosting: harden the shared server.** eco.atro.in stays on the current server (shared with
  other live projects). There is no new provider and no managed database for now; moving to a
  dedicated host is a later step, taken when traffic needs it. This replaces the roadmap's
  "managed PostgreSQL / Redis / S3" items.
- **Play Store:** the owner has a Google Play developer account. This phase prepares the app
  bundles, listing text and policies; the owner uploads them in Play Console with a guide.

## Principles

- **No deployment without approval.** Server changes (backups, alerts, staging) are prepared in
  the repo and applied in one approved deployment at the end of the phase.
- **Don't affect the other projects on the server.** Every new container has a memory limit.
  Nothing binds host ports. Caddy is only ever appended to, validated, then reloaded.
- **Never mark incomplete work as done.** Items that need the owner (accounts, sign-offs, a real
  payment) are listed as open in the report, not ticked.

## Order of work

1. Key rotation for the encryption keys
2. Store policies (legal pages)
3. Image resizing
4. Operations: backups, restore drill, health alerts, staging
5. Play Store release preparation
6. Security review
7. Launch checklist and report

Each step is committed separately, with its tests passing.

## 1. Key rotation

The single Fernet keys used today cannot be rotated: changing one makes stored data unreadable.

- Each key accepts a list: `<NAME>_ENCRYPTION_KEY` is the current key (it encrypts) and
  `<NAME>_ENCRYPTION_OLD_KEYS` (comma separated) are older keys that can still decrypt
  (`MultiFernet`). This applies to `PAYMENT`, `MFA` and `EMAIL`.
- `manage.py rotate_encryption_keys [--dry-run]` re-encrypts every stored secret with the current
  key:
  - Razorpay key secret and webhook secret;
  - sellers' bank account numbers;
  - MFA secrets (active and pending);
  - stores' SMTP passwords.

  It runs across all stores, in batches and transactions, and prints counts only.
- Rotation procedure in `docs/operations.md`:
  1. add the new key and move the old one to `_OLD_KEYS`;
  2. restart;
  3. run the command;
  4. remove the old key.
- Tests: data encrypted with the old key is readable after the key changes; after rotation it
  decrypts with only the new key; a dry run changes nothing.

## 2. Store policies (legal pages)

Stores have no terms, privacy or refund pages today. The Play Store requires a privacy-policy URL.

- **Model.** A new `StorePolicy` model per store:
  - `kind`: one of `terms`, `privacy`, `refund`, `shipping`;
  - `title` and `body`;
  - `updated_at`.
- **Body format.** A small safe text format: paragraphs, `#`/`##` headings, `-` lists and
  links. Everything else is escaped, and no raw HTML is allowed.
- **Starter text.** Generated from the store's name, contact email and address. Each policy is
  clearly marked as a draft to review, and nothing is published until the store saves it.
- **Admin.** A "Policies" screen with an editor, preview, "Start from the template" and
  publish/unpublish. Gated by a new `store.policies.manage` permission.
- **Storefront.**
  - Pages at `/policies/<kind>`.
  - Footer links to the published policies.
  - A consent line at checkout ("By placing this order you agree to the Terms and Refund policy"),
    shown only when those policies are published.
- **Apps.** Links in both apps' account and settings screens. The privacy-policy URL for the Play
  listing is `https://<store host>/policies/privacy`.
- **Tests.** Isolation between stores; unpublished pages return 404; escaping (no HTML or script
  injection); permission checks.

## 3. Image resizing

Product images are served at their original size (a Phase 4 gap).

- **Variants on upload.** When a `MediaAsset` is uploaded, WebP variants are made at widths 320,
  640 and 1280 (never upscaled), using Pillow in a Celery task. They are stored next to the
  original, and the asset records which widths exist.
- **API.** Image fields include `srcset` data. Older clients keep using `url`.
- **Storefront.** `srcset`/`sizes` on product cards, product pages and image sections.
- **Mobile apps.** The apps request the closest width.
- **Backfill.** `manage.py build_image_variants [--store <slug>]` covers existing uploads.
- **Tests.** Sizes and formats, no upscaling, isolation between stores, the backfill being
  idempotent, and query budgets unchanged.

## 4. Operations

All of this is in `deploy/eco/ops/`, installed on the server only with approval.

- **Backups.** A nightly host cron job runs:
  - `pg_dump -Fc` of the commerce database;
  - a tar of the media and private volumes.

  Both go to `/opt/backups/eco/`; 14 days are kept, with a checksum file.

  **Off-server copy:** optional, through `rclone` to a remote the owner chooses (Google Drive
  works on the free tier). It is off until configured: a backup kept on the same disk does not
  survive losing the server.
- **Restore drill.** `restore-drill.sh` restores the latest dump into a scratch database inside
  `eco-postgres`, runs `migrate --check` and the RLS query from `docs/operations.md`, then drops
  the scratch database. It runs once before launch, then monthly.
- **Health checks and alerts.** `manage.py ops_check` checks:
  - database and Redis;
  - the age of the oldest Celery task in the queue;
  - free disk space;
  - backup freshness;
  - certificate expiry for the store hosts.

  On any failure it emails the platform admins, at most once an hour per problem. It runs every
  5 minutes from host cron. Sentry stays optional (`SENTRY_DSN`, which needs an account).
- **Staging.** A second compose project, `eco-staging`, at `staging.eco.atro.in`:
  - its own database, volumes and network, with small memory limits;
  - copied from production images, with demo data only;
  - used for upgrade rehearsals and the load test.
- **Load test.** `scripts/loadtest.py` runs against staging, never production. The results set
  response-time targets in `docs/operations.md`.
- **PgBouncer: not added in this phase.** Connections are per request, and the server runs two
  web workers plus one Celery worker against `max_connections=60`. It is added when staging
  measurements show connection pressure. The report records this as a decision, not as done.

## 5. Play Store release preparation

- **Release bundles.** Gradle builds Android App Bundles (`flutter build appbundle`).
  - The version comes from `pubspec.yaml` (`version: x.y.z+build`).
  - The release guide explains how to raise the build number for each upload.
- **White-label support.** Gradle properties `-PappId` and `-PappLabel` set a store-specific app
  ID and name; the defaults stay the same. The Firebase app must match the app ID; the guide
  covers adding one.
- **Target SDK.** The target SDK meets the current Play requirement; this is checked and the
  version pinned explicitly.
- **Store listing drafts** in `docs/play-store/`:
  - short and full descriptions;
  - a screenshot list;
  - answers for the data-safety and content-rating forms, matching what the apps actually collect
    (account email and name, addresses, order history, device push token; no location, no ads);
  - the privacy-policy URL from step 2.
- **Account deletion** (added during the step: Google Play requires it for apps with in-app
  sign-up, and the customer app had none):
  - `POST /api/v1/store/account/delete` with the password. It anonymises the account (name,
    email, phone, password, MFA, sessions) and deletes addresses, wishlist, cart, push tokens,
    preferences and reviews. Orders stay, linked to the emptied account, for tax records;
  - in the customer app (My account → Delete account) and on the web at `/account/delete`,
    which also works signed out, so the Play listing can link to it;
  - the privacy-policy draft says how to do it.
- **Release guide** (`docs/play-store/release-guide.md`):
  - upload key versus Play App Signing;
  - internal testing track first;
  - then production.

## 6. Security review

- **Dependency audits:** `pip-audit` for the backend, `pnpm audit` for web, and
  `flutter pub outdated` for the apps. Fix high and critical findings, or record why each is not
  exploitable.
- **Live check of eco.atro.in:** security headers, the TLS configuration, and cookie flags.
- **Code review** against the OWASP checklist, covering:
  - auth (login throttling, password reset, MFA, session revocation, JWT handling);
  - payments (signature verification, webhook replay, amounts decided on the server);
  - guest order links;
  - file uploads (type and size checks, image decompression bombs);
  - CSV import (formula injection on export).
- **Findings** go in the report with their fixes. A paid penetration test stays an owner decision.

## 7. Launch checklist and report

`docs/launch-checklist.md` lists every launch item, with an owner and a status:
- legal pages reviewed by the store;
- GST invoice format sign-off;
- a live-mode payment test with a real low-value order;
- a rollback rehearsal on staging;
- backups copied off the server;
- alert email received;
- Play listing submitted.

Items that need the owner stay open until the owner does them.
