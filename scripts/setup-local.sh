#!/usr/bin/env bash
# Generates random local secrets into .env (only for keys that are empty), builds images, runs
# migrations, starts the stack and creates the default local tenant/admin (see create-local-account.sh).
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || cp .env.example .env

rand() { python3 -c "import secrets; print(secrets.token_urlsafe(32))"; }
fernet() { python3 -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"; }

set_if_empty() {
  local key="$1" value="$2"
  if grep -qE "^${key}=$" .env; then
    sed -i.bak "s|^${key}=$|${key}=${value}|" .env && rm -f .env.bak
  fi
}

for k in POSTGRES_PASSWORD IDENTITY_DB_PASSWORD INVENTORY_DB_PASSWORD VAULT_DB_PASSWORD PROCUREMENT_DB_PASSWORD \
         OPERATIONS_DB_PASSWORD COMMUNICATION_DB_PASSWORD SYSTEM_DB_PASSWORD JWT_SECRET INTERNAL_SERVICE_TOKEN \
         PLATFORM_ADMIN_KEY SESSION_SECRET; do
  set_if_empty "$k" "$(rand)"
done
set_if_empty SETTINGS_ENCRYPTION_KEY "$(fernet)"
set_if_empty INVENTORY_ENCRYPTION_KEY "$(fernet)"
set_if_empty VAULT_MASTER_KEYS "k1:$(fernet)"
# pgweb database UI sign-in (only fills empty values)
./scripts/pgweb-env.sh
# myEye secrets, engine socket (only fills empty values)
./scripts/myeye-env.sh

echo "Secrets written to .env"
COMPOSE=./scripts/compose.sh   # Podman or Docker, see scripts/compose.sh
./scripts/check-memory.sh
$COMPOSE build
$COMPOSE up -d citus redis elasticsearch mailpit
echo "Waiting for PostgreSQL..."
for _ in $(seq 1 60); do
  if $COMPOSE exec -T citus pg_isready -U postgres >/dev/null 2>&1; then break; fi
  sleep 2
done
$COMPOSE --profile migrate run --rm migrate

# Default local sign-in. Set SKIP_LOCAL_ACCOUNT=1 to only build and migrate.
if [ "${SKIP_LOCAL_ACCOUNT:-0}" = "1" ]; then
  echo "Run 'make up' to start every service, then 'make local-account'. Web UI: http://localhost:3000"
  exit 0
fi
$COMPOSE up -d
./scripts/create-local-account.sh
