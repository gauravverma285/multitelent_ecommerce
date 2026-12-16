# Launch checklist: eco.atro.in

Every item that has to be true before the store is announced. **Owner** means the store owner; **ops** means
whoever runs the server (the person who deploys). An item is ticked only when it has really been
done and checked; the date and how it was checked go in the last column.

Status as of 2026-12-16: the Phase 16 code is built and tested locally and is **not deployed
yet**. Server items wait for the owner's approval of the deployment.

## Code and server (ops)

| # | Item | Status | How it is checked |
|---|---|---|---|
| 1 | Phase 16 code deployed (migrations: accounts 0005, builder 0004, policies 0001–0002) | Open: needs owner approval | `docker compose ps` healthy; `showmigrations` shows them applied; all sites on the shared server answer as before |
| 2 | Smaller image copies built for existing images | Open, after 1 | `manage.py build_image_variants` on production; product pages carry `srcset` |
| 3 | Backups run every night | Open, after 1 | `ops/backup.sh` installed with cron; a first run's status file says OK |
| 4 | Restore drill passed | Open, after 3 | `ops/restore-drill.sh` restores the last backup into a scratch database, checks RLS and row counts |
| 5 | Backups copied off the server | Open: needs the owner's storage account | `rclone` remote set in `/etc/eco-ops.env`; the copy shows up at the remote |
| 6 | Health alerts reach a person | Open, after 1 | `ops/ops-check.sh` in cron; a test alert (stop the worker briefly on staging, or `send_ops_alert`) arrives by email |
| 7 | External uptime monitor | Open: owner's choice of service | Monitor on `https://eco.atro.in/healthz` alerts the owner when it fails |
| 8 | Rollback rehearsed on staging | Open, after 1 | Deploy the release to staging, roll back to the previous image tag, store still works ([deploy/eco/README.md](../deploy/eco/README.md), "Releasing through staging") |
| 9 | Security headers live | Open, after 1 | Pages send HSTS and CSP; see [security-review-2026-12.md](security-review-2026-12.md) |
| 10 | Encryption keys backed up | Open | The three `*_ENCRYPTION_KEY` values are kept outside the server (password manager); without them payment, SMTP and MFA secrets cannot be read after a restore |

## Store (owner)

| # | Item | Status | How it is checked |
|---|---|---|---|
| 11 | Policies written and published | Open | Admin → Settings → Policies: terms, privacy, refund and shipping filled in (no `[[...]]` left) and published; links show in the footer and the apps |
| 12 | Policies reviewed by a lawyer | Open | The drafts are a starting point, not legal advice |
| 13 | GST invoice format signed off | Open | Owner (or their accountant) checks a real invoice PDF: GSTIN, HSN codes, CGST/SGST/IGST split, invoice numbering |
| 14 | Live-mode payment test | Open | Razorpay live keys in Admin → Payments; one real low-value order paid online, confirmed by the webhook, then refunded from the admin; the refund reaches the card or UPI account |
| 15 | Email sending from the store's own domain | Open (DNS and SMTP items from the deployment notes) | SPF and DKIM set; an order email lands in the inbox, not spam |
| 16 | Real catalogue, prices, stock and shipping rates | Open | Demo data removed or hidden; a test order with shipping looks right |

## Apps on Google Play (owner)

| # | Item | Status | How it is checked |
|---|---|---|---|
| 17 | Final app ids and names chosen; Firebase Android apps added for them | Open | [play-store/release-guide.md](play-store/release-guide.md) step 0 |
| 18 | Store listing, data safety and content rating filled in | Open | [play-store/listing.md](play-store/listing.md), [data-safety.md](play-store/data-safety.md), [app-content.md](play-store/app-content.md) |
| 19 | Internal test passed on real phones | Open | Sign up, order, push, policies, account deletion, from the Play-installed build |
| 20 | Closed test of 12 testers for 14 days, if the Play account is a new personal account | Open (may not apply) | Play Console shows production access granted |
| 21 | Listing submitted and approved | Open | Production release live on Play |

## After launch (first week)

- Check the ops alert email and `ops-check` state each day.
- Look at Play Console's Android vitals for crashes.
- Look at the audit log for `payments.signature_rejected` and `payments.amount_mismatch`.
- Confirm that the nightly backup ran and that the off-server copy exists.
