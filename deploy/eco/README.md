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

## Backups

```sh
docker exec eco-postgres pg_dump -U postgres -Fc commerce > /opt/backups/eco-$(date +%F).dump
docker run --rm -v eco_media:/m -v /opt/backups:/b alpine tar czf /b/eco-media-$(date +%F).tgz -C /m .
```

See `docs/operations.md` for the full runbook.
