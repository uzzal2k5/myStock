# System & Search Gateway

Dynamic tenant settings (paths, URLs, SMTP/IMAP, AD/LDAP/SSO) with secret encryption and immediate Redis cache invalidation, the internal settings API used by every service's DynamicConfigManager, and tenant-filtered Elasticsearch global search. `python -m app.worker` runs the search indexer.

- **Port:** 8007
- **Base path:** `/api/v1/system` (OpenAPI at `/api/v1/system/openapi.json`, docs at `/api/v1/system/docs`)
- **Database:** `system_db` (own logical database; tables: tenant_settings), RLS forced on every tenant table
- **Health:** `/health/live`, `/health/ready`; Prometheus metrics at `/metrics`

## Layout

```
app/
  models/            domain entities, value objects and events; models/db/ = SQLAlchemy tables
  schemas/           Pydantic request/response models
  services/          business logic (use cases), repositories, messaging, external clients, consumers
  routes/            FastAPI routers (*_routes.py, declare require_permission) and handlers (*_controllers.py)
  core/              settings, database session, dependency wiring
  main.py            app factory (uvicorn app.main:create_app --factory)
  worker.py          background worker (python -m app.worker)
migrations/          forward-only SQL (python -m tenant_db.migrate)
tests/{unit,integration,contract}
```

## Run locally

```bash
make install SERVICE=system-search-gateway            # from the repo root: shared packages + this service
cp services/system-search-gateway/.env.example services/system-search-gateway/.env   # fill in secrets
python -m tenant_db.migrate --dir services/system-search-gateway/migrations
cd services/system-search-gateway && uvicorn app.main:create_app --factory --port 8007
```

## Worker

```bash
python -m app.worker
```

## Test

```bash
make test SERVICE=system-search-gateway   # needs a local PostgreSQL (TEST_ADMIN_DATABASE_URL), Redis is faked
```

## Environment

See [.env.example](.env.example). Every variable is a bootstrap secret or infrastructure endpoint;
no operational path, URL or mail server is hardcoded in the source.
