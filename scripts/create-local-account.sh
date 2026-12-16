#!/usr/bin/env bash
# Creates (or finds) the default LOCAL DEVELOPMENT tenant and its admin, then prints the sign-in
# credentials. Safe to run again: an existing tenant is looked up instead of created.
#
# Local development only: it talks to the identity service published on the host by
# docker-compose.yml and reads PLATFORM_ADMIN_KEY / INTERNAL_SERVICE_TOKEN from .env.
#
# Every default can be overridden with an environment variable (or a line in .env):
#   LOCAL_TENANT_NAME        default: Local Dev
#   LOCAL_TENANT_SUBDOMAIN   default: local
#   LOCAL_ADMIN_NAME         default: Local Admin
#   LOCAL_ADMIN_EMAIL        default: admin@example.com
#   LOCAL_ADMIN_PASSWORD     default: random, generated once and saved to .env
#   IDENTITY_URL             default: http://localhost:8001
#   WEB_URL                  default: http://localhost:3000
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || { echo ".env not found; run ./scripts/setup-local.sh first" >&2; exit 1; }

env_get() { grep -E "^$1=" .env | tail -n1 | cut -d= -f2- || true; }

env_set() {
  local key="$1" value="$2"
  if grep -qE "^${key}=" .env; then
    sed -i.bak "s|^${key}=.*|${key}=${value}|" .env && rm -f .env.bak
  else
    printf '%s=%s\n' "$key" "$value" >> .env
  fi
}

# Environment variable > .env > default.
pick() { local key="$1" default="$2"; local v="${!key:-}"; [ -n "$v" ] || v="$(env_get "$key")"; echo "${v:-$default}"; }

TENANT_NAME="$(pick LOCAL_TENANT_NAME 'Local Dev')"
SUBDOMAIN="$(pick LOCAL_TENANT_SUBDOMAIN local)"
ADMIN_NAME="$(pick LOCAL_ADMIN_NAME 'Local Admin')"
ADMIN_EMAIL="$(pick LOCAL_ADMIN_EMAIL admin@example.com)"
ADMIN_PASSWORD="$(pick LOCAL_ADMIN_PASSWORD '')"
IDENTITY_URL="$(pick IDENTITY_URL http://localhost:8001)"
WEB_URL="$(pick WEB_URL http://localhost:3000)"
PLATFORM_ADMIN_KEY="$(env_get PLATFORM_ADMIN_KEY)"
INTERNAL_SERVICE_TOKEN="$(env_get INTERNAL_SERVICE_TOKEN)"
[ -n "$PLATFORM_ADMIN_KEY" ] || { echo "PLATFORM_ADMIN_KEY is empty in .env" >&2; exit 1; }

if [ -z "$ADMIN_PASSWORD" ]; then
  # Meets the identity password policy: 12+ chars with upper, lower, digit and symbol.
  ADMIN_PASSWORD="$(python3 -c 'import secrets; print("Local-" + secrets.token_hex(6) + "-Aa1!")')"
fi
# Keep the values in .env so later runs print the same credentials.
env_set LOCAL_TENANT_SUBDOMAIN "$SUBDOMAIN"
env_set LOCAL_ADMIN_EMAIL "$ADMIN_EMAIL"
env_set LOCAL_ADMIN_PASSWORD "$ADMIN_PASSWORD"

echo "Waiting for the identity service at $IDENTITY_URL ..."
for i in $(seq 1 90); do
  if curl -fsS "$IDENTITY_URL/health/ready" >/dev/null 2>&1; then break; fi
  [ "$i" -eq 90 ] && { echo "Identity service did not become ready; is the stack up? (make up)" >&2; exit 1; }
  sleep 2
done

body="$(TENANT_NAME="$TENANT_NAME" SUBDOMAIN="$SUBDOMAIN" ADMIN_NAME="$ADMIN_NAME" ADMIN_EMAIL="$ADMIN_EMAIL" \
  ADMIN_PASSWORD="$ADMIN_PASSWORD" python3 -c 'import json, os
print(json.dumps({"name": os.environ["TENANT_NAME"], "subdomain": os.environ["SUBDOMAIN"],
                  "admin_full_name": os.environ["ADMIN_NAME"], "admin_email": os.environ["ADMIN_EMAIL"],
                  "admin_password": os.environ["ADMIN_PASSWORD"]}))')"

resp_file="$(mktemp)"; trap 'rm -f "$resp_file"' EXIT
status="$(curl -sS -o "$resp_file" -w '%{http_code}' -X POST "$IDENTITY_URL/api/v1/identity/tenants" \
  -H "X-Platform-Admin-Key: $PLATFORM_ADMIN_KEY" -H 'content-type: application/json' -d "$body")"

case "$status" in
  201)
    TENANT_ID="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["tenant_id"])' "$resp_file")"
    note="Created the local tenant and admin."
    ;;
  409)
    curl -fsS -o "$resp_file" "$IDENTITY_URL/internal/v1/tenants/active" -H "X-Internal-Token: $INTERNAL_SERVICE_TOKEN"
    TENANT_ID="$(python3 -c 'import json, sys
print(next((t["tenant_id"] for t in json.load(open(sys.argv[1])) if t["subdomain"] == sys.argv[2]), ""))' \
      "$resp_file" "$SUBDOMAIN")"
    [ -n "$TENANT_ID" ] || { echo "Subdomain '$SUBDOMAIN' exists but is not active" >&2; exit 1; }
    note="The local tenant already exists; the password is the one saved in .env."
    ;;
  *)
    echo "Tenant creation failed (HTTP $status):" >&2; cat "$resp_file" >&2; echo >&2
    exit 1
    ;;
esac
env_set LOCAL_TENANT_ID "$TENANT_ID"

cat <<EOF

$note
================ Local sign-in (development only) ================
  URL        $WEB_URL
  Tenant ID  $TENANT_ID
  Email      $ADMIN_EMAIL
  Password   $ADMIN_PASSWORD
==================================================================
These are saved in .env (LOCAL_*). Run 'make local-account' to print them again.
EOF
