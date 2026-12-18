#!/usr/bin/env bash
# Creates (or re-passwords) the read-only myeye_monitor role in the local Citus container.
# Needed once for database volumes that were initialised before myEye existed.
set -euo pipefail
cd "$(dirname "$0")/.."
pw="$(grep -E '^MYEYE_PG_MONITOR_PASSWORD=' .env | cut -d= -f2-)"
[ -n "$pw" ] || { echo "MYEYE_PG_MONITOR_PASSWORD is empty: run scripts/myeye-env.sh first" >&2; exit 1; }
./scripts/compose.sh exec -T citus psql -U postgres -d postgres -v ON_ERROR_STOP=1 -v pw="$pw" -f - \
  < infrastructure/myeye/scripts/create-monitor-role.sql
echo "myeye_monitor role ready"
