#!/bin/bash
# Health check for the eco-commerce stack, every 5 minutes from cron (crontab.example).
# Emails the platform operators (manage.py send_ops_alert) when a problem starts, repeats every
# REPEAT_HOURS while it lasts, and once more when it is resolved. Read-only: it never restarts
# anything. If the backend container itself is down, the alert is sent through the worker; if
# both are down, it is written to the system log (journalctl -t eco-ops) - pair this with an
# external uptime monitor on https://eco.atro.in/healthz.
set -uo pipefail
[ -r /etc/eco-ops.env ] && . /etc/eco-ops.env
STATE=${STATE_DIR:-/var/lib/eco-ops}
HOSTS=${CHECK_HOSTS:-"eco.atro.in console.eco.atro.in"}
DISK_MAX=${DISK_MAX_PERCENT:-85}
BACKUP_DIR=${BACKUP_DIR:-/opt/backups/eco}
BACKUP_MAX_AGE_H=${BACKUP_MAX_AGE_HOURS:-26}
CERT_MIN_DAYS=${CERT_MIN_DAYS:-14}
REPEAT_H=${REPEAT_HOURS:-6}
CONTAINERS="eco-postgres eco-redis eco-backend eco-worker eco-beat eco-admin eco-storefront eco-proxy"
mkdir -p "$STATE"
declare -A problems=()
problem() { problems["$1"]="$2"; }

# Containers
for c in $CONTAINERS; do
  [ "$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" = true ] \
    || problem "container-$c" "Container $c is not running."
done

# HTTPS through the shared Caddy
for h in $HOSTS; do
  code=$(curl -s -o /dev/null -m 15 -w '%{http_code}' --resolve "$h:443:127.0.0.1" "https://$h/healthz")
  [ "$code" = 200 ] || problem "http-$h" "https://$h/healthz answered $code (expected 200)."
  end=$(echo | timeout 15 openssl s_client -servername "$h" -connect 127.0.0.1:443 2>/dev/null \
        | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)
  if [ -n "$end" ]; then
    days=$(( ($(date -d "$end" +%s) - $(date +%s)) / 86400 ))
    [ "$days" -ge "$CERT_MIN_DAYS" ] || problem "cert-$h" "The certificate for $h expires in $days day(s)."
  else
    problem "cert-$h" "Could not read the certificate for $h."
  fi
done

# Application (database, cache, Celery heartbeat, queue)
if out=$(docker exec eco-backend python manage.py ops_check 2>&1); then :; else
  problem "app" "Application check failed:
$out"
fi

# Disk
used=$(df -P / | awk 'NR==2 {gsub("%", "", $5); print $5}')
[ "$used" -le "$DISK_MAX" ] || problem "disk" "The server disk is ${used}% full (limit ${DISK_MAX}%)."

# Backups
latest=$(ls -1t "$BACKUP_DIR"/eco-db-*.dump 2>/dev/null | head -1)
if [ -z "$latest" ]; then
  problem "backup" "No database backup found in $BACKUP_DIR."
else
  age_h=$(( ($(date +%s) - $(stat -c %Y "$latest")) / 3600 ))
  [ "$age_h" -le "$BACKUP_MAX_AGE_H" ] || problem "backup" "The newest database backup is ${age_h} hours old."
fi
grep -q '^failed' "$BACKUP_DIR/last-status" 2>/dev/null \
  && problem "backup-failed" "The last backup run failed: $(cat "$BACKUP_DIR/last-status")."

# Alerts
send() {  # subject, body
  for c in eco-backend eco-worker; do
    printf '%s\n' "$2" | docker exec -i "$c" python manage.py send_ops_alert --subject "$1" > /dev/null 2>&1 && return 0
  done
  logger -t eco-ops "ALERT NOT SENT: $1 - $2"
  return 1
}
now=$(date +%s)
for key in "${!problems[@]}"; do
  f="$STATE/$(echo "$key" | tr -c 'A-Za-z0-9.-' '_')"
  if [ ! -f "$f" ] || [ $(( now - $(stat -c %Y "$f") )) -ge $(( REPEAT_H * 3600 )) ]; then
    first=$([ -f "$f" ] && cat "$f" || date -u +%FT%TZ)
    send "Problem: $key" "${problems[$key]}

Since: $first (checked $(date -u +%FT%TZ) on $(hostname))." && { echo "$first" > "$f"; touch "$f"; }
  fi
done
for f in "$STATE"/*; do
  [ -f "$f" ] || continue
  key=$(basename "$f")
  found=0
  for k in "${!problems[@]}"; do
    [ "$(echo "$k" | tr -c 'A-Za-z0-9.-' '_')" = "$key" ] && found=1
  done
  if [ "$found" = 0 ]; then
    send "Resolved: $key" "Resolved at $(date -u +%FT%TZ); the problem started $(cat "$f")." && rm -f "$f"
  fi
done
exit 0
