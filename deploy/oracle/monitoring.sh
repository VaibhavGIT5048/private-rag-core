#!/usr/bin/env bash
# Starts or stops the monitoring agent (compose.monitoring.yml). Run by hand on the VM, once:
#   sudo install -m 600 /dev/null /opt/citely/datadog.env     # then put  DD_API_KEY=...  in it
#   ./monitoring.sh up
# DATADOG_ENV_FILE overrides the key file's path (tests only).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KEY_FILE="${DATADOG_ENV_FILE:-/opt/citely/datadog.env}"

fail() { echo "monitoring.sh: $*" >&2; exit 1; }

case "${1:-}" in
  up)
    [ -f "$KEY_FILE" ] || fail "$KEY_FILE does not exist. Create it with mode 600 and one line:  DD_API_KEY=<your Datadog API key>"
    mode="$(stat -c '%a' "$KEY_FILE" 2>/dev/null || stat -f '%Lp' "$KEY_FILE")"
    [ "$mode" = 600 ] || fail "$KEY_FILE must have mode 600 (it has $mode): chmod 600 $KEY_FILE"
    grep -q '^DD_API_KEY=.\+' "$KEY_FILE" || fail "$KEY_FILE must contain a line  DD_API_KEY=<key>"
    docker network inspect citely-metrics >/dev/null 2>&1 || docker network create citely-metrics >/dev/null
    docker compose -p citely-monitoring -f "$HERE/compose.monitoring.yml" up -d --wait --wait-timeout 120
    ;;
  down)
    docker compose -p citely-monitoring -f "$HERE/compose.monitoring.yml" down
    ;;
  *)
    fail "usage: monitoring.sh up | down"
    ;;
esac
