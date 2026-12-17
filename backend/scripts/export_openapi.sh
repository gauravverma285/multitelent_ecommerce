#!/usr/bin/env sh
# Export one OpenAPI document per API namespace for client generation.
set -eu
cd "$(dirname "$0")/.."
OUT="${1:-../web/packages/api-client/openapi}"
export DJANGO_SETTINGS_MODULE="${DJANGO_SETTINGS_MODULE:-config.settings.test}"
for ns in platform admin store seller public; do
  python manage.py spectacular --urlconf "config.api.$ns" --file "$OUT/$ns.yaml" --validate --fail-on-warn
done
echo "OpenAPI documents written to $OUT"
