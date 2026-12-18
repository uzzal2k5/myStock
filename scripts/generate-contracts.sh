#!/usr/bin/env bash
# Regenerates contracts/openapi/<service>.v1.yaml from each FastAPI app (no DB or Redis needed).
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python}
for svc in identity-service inventory-service vault-service procurement-service operations-service \
           communication-service system-search-gateway myeye-service; do
  (cd "services/$svc" && "$PY" - "$svc" <<'PYEOF'
import sys
import yaml  # pyyaml
from fastapi.openapi.utils import get_openapi
import importlib, pkgutil
from fastapi import FastAPI

svc = sys.argv[1]
routes_pkg = importlib.import_module("app.routes")
api = FastAPI(title=svc, version="1.0.0")
for mod in pkgutil.iter_modules(routes_pkg.__path__):
    m = importlib.import_module(f"app.routes.{mod.name}")
    if hasattr(m, "router"):  # app/routes also holds the request handlers
        api.include_router(m.router)
spec = get_openapi(title=svc, version="1.0.0", routes=api.routes)
with open(f"../../contracts/openapi/{svc}.v1.yaml", "w") as fh:
    yaml.safe_dump(spec, fh, sort_keys=False)
print(f"wrote contracts/openapi/{svc}.v1.yaml")
PYEOF
  )
done
