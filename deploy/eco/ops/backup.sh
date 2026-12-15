#!/bin/bash
# Nightly backup of the eco-commerce stack (cron: see crontab.example).
#   - database: pg_dump -Fc, checked with pg_restore --list;
#   - files: the media and private volumes;
#   - secrets: deploy/eco/.env, the JWT keys and /opt/eco-commerce-secrets (kept on this server;
#     copied off it only to an encrypted remote, see ops.env.example).
# Runs at low CPU and I/O priority so the other projects on the server are not slowed down.
# Writes "ok <time>" or "failed <time>" to $BACKUP_DIR/last-status for ops-check.sh.
set -euo pipefail
[ -r /etc/eco-ops.env ] && . /etc/eco-ops.env
DIR=${BACKUP_DIR:-/opt/backups/eco}
KEEP=${KEEP_DAYS:-14}
STACK=/opt/eco-commerce/deploy/eco
ts=$(date -u +%Y%m%dT%H%MZ)
umask 077
mkdir -p "$DIR"
chmod 700 "$DIR"
trap 'echo "failed $(date -u +%FT%TZ)" > "$DIR/last-status"; rm -f "$DIR"/*.part' ERR
low() { nice -n 15 ionice -c3 "$@"; }

# Database
low docker exec eco-postgres pg_dump -U postgres -Fc commerce > "$DIR/eco-db-$ts.dump.part"
docker exec -i eco-postgres pg_restore --list < "$DIR/eco-db-$ts.dump.part" > /dev/null
mv "$DIR/eco-db-$ts.dump.part" "$DIR/eco-db-$ts.dump"

# Files (read-only mounts; small throwaway container)
low docker run --rm --memory 128m --network none \
  -v eco_media:/backup/media:ro -v eco_private:/backup/private:ro -v "$DIR":/out \
  alpine:3 tar czf "/out/eco-files-$ts.tgz.part" -C /backup media private
mv "$DIR/eco-files-$ts.tgz.part" "$DIR/eco-files-$ts.tgz"

# Secrets
tmp=$(mktemp -d)
docker run --rm --memory 64m --network none -v eco_jwtkeys:/k:ro -v "$tmp":/out \
  alpine:3 sh -c 'cp /k/* /out/ && chmod 600 /out/*'
tar czf "$DIR/eco-secrets-$ts.tgz.part" \
  -C "$STACK" .env -C "$tmp" . \
  $( [ -d /opt/eco-commerce-secrets ] && echo "-C /opt eco-commerce-secrets" )
rm -rf "$tmp"
mv "$DIR/eco-secrets-$ts.tgz.part" "$DIR/eco-secrets-$ts.tgz"

chmod 600 "$DIR"/eco-*-"$ts".*
(cd "$DIR" && sha256sum "eco-db-$ts.dump" "eco-files-$ts.tgz" "eco-secrets-$ts.tgz" > "eco-$ts.sha256")

# Retention
find "$DIR" -maxdepth 1 -name 'eco-*' -mtime +"$KEEP" -delete

# Off-server copy
if [ -n "${RCLONE_REMOTE:-}" ]; then
  files=(--include "eco-db-$ts.dump" --include "eco-files-$ts.tgz" --include "eco-$ts.sha256")
  [ "${RCLONE_INCLUDE_SECRETS:-0}" = 1 ] && files+=(--include "eco-secrets-$ts.tgz")
  low rclone copy "$DIR" "$RCLONE_REMOTE" "${files[@]}"
  rclone delete --min-age "${KEEP}d" "$RCLONE_REMOTE" || true
fi

echo "ok $ts $(du -sh "$DIR" | cut -f1)" > "$DIR/last-status"
