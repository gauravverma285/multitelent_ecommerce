#!/bin/bash
# Restore drill (docs/operations.md, "Backups and restore"): run once before launch, then monthly.
# Restores the newest database backup into a scratch database inside eco-postgres, checks it, and
# drops it again. The live database is only read (for comparison), never changed.
#   ./restore-drill.sh [path/to/eco-db-*.dump]
set -euo pipefail
[ -r /etc/eco-ops.env ] && . /etc/eco-ops.env
DIR=${BACKUP_DIR:-/opt/backups/eco}
DB=restore_drill
dump=${1:-$(ls -1t "$DIR"/eco-db-*.dump 2>/dev/null | head -1)}
[ -n "$dump" ] && [ -f "$dump" ] || { echo "No backup found in $DIR" >&2; exit 1; }
psql() { docker exec -i eco-postgres psql -U postgres -v ON_ERROR_STOP=1 -At "$@"; }
cleanup() { psql -d postgres -c "DROP DATABASE IF EXISTS $DB" > /dev/null || true; }
trap cleanup EXIT

echo "Backup:   $dump ($(du -h "$dump" | cut -f1), $(date -r "$dump" -u +%FT%TZ))"
sha="$(dirname "$dump")/eco-$(basename "$dump" | sed -E 's/^eco-db-(.*)\.dump$/\1/').sha256"
if [ -f "$sha" ]; then
  (cd "$(dirname "$dump")" && grep " $(basename "$dump")\$" "$(basename "$sha")" | sha256sum -c --quiet -) \
    && echo "Checksum: ok"
fi

cleanup
psql -d postgres -c "CREATE DATABASE $DB" > /dev/null
start=$(date +%s)
docker exec -i eco-postgres pg_restore -U postgres -d "$DB" --exit-on-error < "$dump"
echo "Restore:  ok in $(( $(date +%s) - start ))s"

fail=0
# 1. Row level security survived the restore (same query as docs/operations.md).
rls=$(psql -d "$DB" -c "SELECT relname FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace AND relname IN (SELECT tablename FROM pg_policies) AND NOT (relrowsecurity AND relforcerowsecurity)")
missing=$(psql -d "$DB" -c "SELECT relname FROM pg_class WHERE relname LIKE ANY (ARRAY['orders_%','catalog_%','promotions_%']) AND relkind = 'r' AND NOT (relrowsecurity AND relforcerowsecurity)")
if [ -z "$rls$missing" ]; then echo "RLS:      ok"; else echo "RLS:      FAILED on: $rls $missing"; fail=1; fi

# 2. Same migrations as the live database (a newer live one means a deploy since the backup).
q="SELECT app || '.' || name FROM django_migrations ORDER BY 1"
diff <(psql -d "$DB" -c "$q") <(psql -d commerce -c "$q") > /tmp/drill-migrations.diff \
  && echo "Migrations: same as live" \
  || echo "Migrations: differ from live (deployed since the backup?):" "$(grep -c '^>' /tmp/drill-migrations.diff) newer live"
rm -f /tmp/drill-migrations.diff

# 3. Data is there: key tables, backup vs live.
printf '%-28s %10s %10s\n' "Table" "Backup" "Live"
for t in tenancy_tenant accounts_user catalog_product orders_order builder_media_asset; do
  b=$(psql -d "$DB" -c "SELECT count(*) FROM $t")
  l=$(psql -d commerce -c "SELECT count(*) FROM $t")
  printf '%-28s %10s %10s\n' "$t" "$b" "$l"
  [ "$b" -gt 0 ] || [ "$l" -eq 0 ] || { echo "  $t is empty in the backup"; fail=1; }
done

[ "$fail" = 0 ] && echo "Restore drill passed." || { echo "Restore drill FAILED."; exit 1; }
