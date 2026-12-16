#!/usr/bin/env bash
# Regenerates contracts/openapi/<service>.v1.yaml from each FastAPI app (no DB or Redis needed).
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python}
for svc in identity-service inventory-service vault-service procurement-service operations-service \
           communication-service system-search-gateway; do
  (cd "services/$svc" && "$PY" - "$svc" <<'PYEOF'
import sys
import yaml  # pyyaml
from fastapi.openapi.utils import get_openapi
from src.api.rest.routes import __path__ as _  # noqa: F401
import importlib, pkgutil
from fastapi import FastAPI

svc = sys.argv[1]
routes_pkg = importlib.import_module("src.api.rest.routes")
app = FastAPI(title=svc, version="1.0.0")
for mod in pkgutil.iter_modules(routes_pkg.__path__):
    m = importlib.import_module(f"src.api.rest.routes.{mod.name}")
    app.include_router(m.router)
spec = get_openapi(title=svc, version="1.0.0", routes=app.routes)
with open(f"../../contracts/openapi/{svc}.v1.yaml", "w") as fh:
    yaml.safe_dump(spec, fh, sort_keys=False)
print(f"wrote contracts/openapi/{svc}.v1.yaml")
PYEOF
  )
done
