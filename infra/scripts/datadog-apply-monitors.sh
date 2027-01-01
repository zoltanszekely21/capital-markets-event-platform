#!/usr/bin/env bash
# Apply all monitors/dashboards/SLOs/synthetics from
# platform/observability/datadog/ to the configured Datadog org.
#
# Required env vars: DD_API_KEY, DD_APP_KEY
# Optional: DD_SITE (default datadoghq.eu)
# Usage: ./datadog-apply-monitors.sh <dev|uat|prod>

set -euo pipefail

ENV="${1:-dev}"
DD_SITE="${DD_SITE:-datadoghq.eu}"
: "${DD_API_KEY:?DD_API_KEY env var is required}"
: "${DD_APP_KEY:?DD_APP_KEY env var is required}"

BASE="https://api.${DD_SITE}/api/v1"
DIR="$(cd "$(dirname "$0")/.." && pwd)/../platform/observability/datadog"

echo "Applying Datadog assets for env=${ENV} (site=${DD_SITE})"

apply_dir() {
  local subdir="$1" endpoint="$2"
  for f in "${DIR}/${subdir}"/*.json; do
    [ -e "$f" ] || continue
    echo "POST ${endpoint} <- $(basename "$f")"
    curl -fsS -X POST "${BASE}/${endpoint}" \
      -H "DD-API-KEY: ${DD_API_KEY}" \
      -H "DD-APPLICATION-KEY: ${DD_APP_KEY}" \
      -H "Content-Type: application/json" \
      -d @"$f" >/dev/null
  done
}

apply_dir "monitors"  "monitor"
apply_dir "dashboards" "dashboard"
apply_dir "slo"       "slo"
apply_dir "synthetic" "synthetics/tests"

echo "Done."
