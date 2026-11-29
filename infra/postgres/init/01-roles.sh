#!/bin/sh
# Runs once, on first start of the Postgres container (docker-entrypoint-initdb.d).
# Creates the non-superuser roles and the application database.
set -eu

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  -v migrator_password="$COMMERCE_MIGRATOR_PASSWORD" \
  -v app_password="$COMMERCE_APP_PASSWORD" \
  -f /docker-entrypoint-initdb.d/roles.sql.inc
