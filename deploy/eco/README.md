# eco.atro.in deployment (shared server)

The server runs other live projects. This stack is isolated:
- its own compose project (`eco-commerce`), networks, volumes and containers (`eco-*`);
- no host ports;
- memory limits on every container;
- images built in a CPU- and memory-capped builder.

HTTPS is terminated by the shared Caddy (`myecatalogs-caddy-1`, config in
`/opt/myecatalogs/deploy/Caddyfile`). Only `eco-proxy` joins the `eco_edge` network that Caddy is
attached to.

| Path on the server | What |
| --- | --- |
| `/opt/eco-commerce` | git checkout of this repository |
| `/opt/eco-commerce/deploy/eco/.env` | secrets (chmod 600, never committed) |
| Docker volumes `eco_pgdata`, `eco_media`, `eco_private`, `eco_jwtkeys` | data |

## Hosts

`PLATFORM_ROOT_DOMAIN=eco.atro.in`. Stores live at `<slug>.eco.atro.in` and the Super Admin
console at `console.eco.atro.in`. These need DNS: either a wildcard record
`*.eco.atro.in A 187.127.149.235`, or one record per host. Each host also needs to be listed in
the eco block of the Caddyfile so that Caddy issues its certificate. `eco.atro.in` itself is the
first store's custom domain.

## First deployment

```sh
git clone https://github.com/gauravverma285/multitelent_ecommerce.git /opt/eco-commerce
cd /opt/eco-commerce/deploy/eco
# .env: generated secrets (see "Environment" below), chmod 600
docker buildx create --name eco-builder --driver docker-container \
  --driver-opt memory=2g --driver-opt memory-swap=2g --driver-opt cpu-quota=100000 --driver-opt cpu-period=100000
for app in backend admin storefront; do ./build.sh $app; done   # one image at a time
docker compose up -d
docker network connect eco_edge myecatalogs-caddy-1   # once; re-run if that Caddy is recreated
# add the eco block to /opt/myecatalogs/deploy/Caddyfile (back it up first), then:
docker exec myecatalogs-caddy-1 caddy validate --config /etc/caddy/Caddyfile
docker exec myecatalogs-caddy-1 caddy reload --config /etc/caddy/Caddyfile
```

## Updating

```sh
cd /opt/eco-commerce && git pull
cd deploy/eco && ./build.sh backend && ./build.sh admin && ./build.sh storefront
docker compose up -d          # the migrate job runs first, then the services restart
```

If `nginx.conf` changed, also run `docker compose up -d --force-recreate --no-deps proxy`: it is
mounted as a single file, and `git pull` replaces the file rather than editing it in place.

Rollback: `git checkout <previous commit>`, rebuild, then `docker compose up -d`. Do not reverse
migrations.

## Adding a store host

Create the store in the console. Then add `<slug>.eco.atro.in` to the eco block's host list in
the Caddyfile, then validate and reload as above. With wildcard DNS no DNS change is needed.

## Environment (`.env`)

| Name | Value |
| --- | --- |
| `DJANGO_SECRET_KEY` | random, 50+ characters |
| `MFA_ENCRYPTION_KEY`, `PAYMENT_ENCRYPTION_KEY`, `EMAIL_ENCRYPTION_KEY` | Fernet keys. **Back them up**: losing them makes stored MFA, payment and store SMTP secrets unreadable. |
| `POSTGRES_SUPERUSER_PASSWORD`, `COMMERCE_MIGRATOR_PASSWORD`, `COMMERCE_APP_PASSWORD` | random |
| `PLATFORM_ROOT_DOMAIN` | `eco.atro.in` |
| `PLATFORM_CONSOLE_HOSTS` | `console.eco.atro.in` |
| `EMAIL_URL`, `DEFAULT_FROM_EMAIL` | The platform sender: console emails, and store emails for stores without their own SMTP (Admin → Email settings). Until set, emails are only logged (`consolemail://`). Gmail: `smtp+tls://<user>%40gmail.com:<app password without spaces>@smtp.gmail.com:587`. |
| `ANTHROPIC_API_KEY` | optional, AI assistant |
| `FCM_CREDENTIALS_FILE` | optional, push notifications: path **inside the backend and worker containers** to the Firebase service-account JSON. Put the JSON in `/opt/eco-commerce-secrets/` on the host (owned by the container's `app` user, mode 0400; compose mounts that folder read-only at `/run/secrets/eco`) and set `/run/secrets/eco/firebase-service-account.json`. Unset = no pushes. |
| `OPS_ALERT_EMAILS`, `OPS_ALERT_PREFIX` | optional, operations alerts (`ops/ops-check.sh`): recipients (comma separated; default: the active platform owners) and a subject prefix such as `[eco.atro.in]`. |
| `SECURE_HSTS_INCLUDE_SUBDOMAINS` | optional, default `false`. HSTS is sent for one year on every host. Set `true` only when every subdomain of every store domain serves HTTPS. |

## Backups and monitoring (`ops/`)

Host scripts, run by cron as root (install once, with the owner's approval):

```sh
cp ops/ops.env.example /etc/eco-ops.env && chmod 600 /etc/eco-ops.env   # adjust if needed
cp ops/crontab.example /etc/cron.d/eco-commerce
./ops/backup.sh            # first backup now
./ops/restore-drill.sh     # prove it restores (before launch, then monthly)
./ops/ops-check.sh         # first check; then every 5 minutes from cron
```

| Script | What it does |
| --- | --- |
| `ops/backup.sh` (nightly, 02:00 IST) | Database dump (checked with `pg_restore --list`), media and private files, and a secrets archive (`.env`, JWT keys, `/opt/eco-commerce-secrets`) in `/opt/backups/eco`, root-only, 14 days kept, with checksums. Runs at low CPU and I/O priority. Optional off-server copy with `rclone` (`RCLONE_REMOTE`); secrets go off the server only to an encrypted remote. |
| `ops/restore-drill.sh` | Restores the newest dump into a scratch database inside `eco-postgres`, checks row-level security, migrations and row counts against the live database, then drops the scratch database. |
| `ops/ops-check.sh` (every 5 min) | Containers running, `https://<host>/healthz` through Caddy, certificate expiry, `manage.py ops_check` (database, cache, Celery heartbeat, queue), disk use, backup age and status. Emails the platform owners (or `OPS_ALERT_EMAILS`) when a problem starts, every 6 hours while it lasts, and when it is resolved. Never restarts anything. |

Alerts are sent through the app's email (`EMAIL_URL`); set `OPS_ALERT_PREFIX=[eco.atro.in]` in
`.env` so they are easy to recognise. If both the backend and the worker are down, the alert
can only go to the system log (`journalctl -t eco-ops`), so also add a free external uptime
monitor on `https://eco.atro.in/healthz`.

Manual restore of a backup: see `docs/operations.md`, "Backups and restore".

## Staging (`staging/`)

A second, smaller copy of the stack (compose project `eco-staging`, containers
`eco-staging-*`, its own database and volumes) at `staging.eco.atro.in` (store) and
`staging-console.eco.atro.in` (console), behind basic auth in Caddy. It holds demo data only
and sends no email (`EMAIL_URL=consolemail://`), push or live payments. **Run it only for a
rehearsal or a load test, then stop it**: its memory limits add up to about 1.7 GB on a shared
server.

One-time setup:
1. `staging/.env` (chmod 600) with its own random secrets, like production's, plus
   `PLATFORM_ROOT_DOMAIN=stg.eco.atro.in`, `PLATFORM_CONSOLE_HOSTS=staging-console.eco.atro.in`,
   `EMAIL_URL=consolemail://`, `OPS_ALERT_PREFIX=[staging]`.
2. Append to the eco part of the Caddyfile (validate, then reload; never restart Caddy):
   ```
   staging.eco.atro.in, staging-console.eco.atro.in {
       basic_auth {
           <user> <hash from: caddy hash-password>
       }
       reverse_proxy eco-staging-proxy:80
   }
   ```
3. `cd staging && docker compose up -d`, then create a platform admin and a demo store and attach
   the staging host: `docker exec eco-staging-backend python manage.py attach_domain --store demo
   --domain staging.eco.atro.in --primary`.

### Releasing through staging

```sh
cd /opt/eco-commerce && git pull
cd deploy/eco && for a in backend admin storefront; do ./build.sh $a next; done
docker buildx stop eco-builder
cd staging && IMAGE_TAG=next docker compose up -d      # migrations run on staging first
# check staging; optional load test (docs/operations.md)
docker compose stop                                    # free the memory again
for a in backend admin storefront; do docker tag eco-commerce-$a:next eco-commerce-$a:latest; done
cd .. && docker compose up -d                           # production
```

See `docs/operations.md` for the full runbook.
