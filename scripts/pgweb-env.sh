#!/usr/bin/env bash
# Fills the pgweb (database web UI) entries of .env when they are missing or empty. Safe to run again.
# myEye's pgweb has its own entries, filled by scripts/myeye-env.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || cp .env.example .env

python3 - <<'PY'
import re
import secrets

defaults = {
    "PGWEB_USER": "admin",
    "PGWEB_PASSWORD": secrets.token_urlsafe(24),
    "PGWEB_DEFAULT_DB": "inventory_db",
}
text = open(".env").read()
for key, value in defaults.items():
    pattern = re.compile(rf"^{re.escape(key)}=(.*)$", re.M)
    m = pattern.search(text)
    if m is None:
        text += ("" if text.endswith("\n") or not text else "\n") + f"{key}={value}\n"
    elif m.group(1) == "":
        text = text[:m.start()] + f"{key}={value}" + text[m.end():]
open(".env", "w").write(text)
PY
