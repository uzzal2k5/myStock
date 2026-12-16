# Procurement Service

Purchase requisitions and purchase orders with workflow draft -> approved -> ordered -> received, vendor quote uploads to the tenant's dynamic `storage_paths.procurement_quotes_dir` (UUID file names, type sniffing), and idempotent PO-to-asset conversion through the inventory internal API.

- **Port:** 8004
- **Base path:** `/api/v1/procurement` (OpenAPI at `/api/v1/procurement/openapi.json`, docs at `/api/v1/procurement/docs`)
- **Database:** `procurement_db` (own logical database; tables: procurement_records), RLS forced on every tenant table
- **Health:** `/health/live`, `/health/ready`; Prometheus metrics at `/metrics`

## Layout

```
src/
  api/rest/{routes,controllers,dtos,middlewares}   inbound HTTP (routes declare require_permission)
  api/consumers/                                   inbound async events
  domain/{entities,value_objects,events,repositories}  pure business rules + ports
  application/{use_cases,services}                 orchestration and transactions
  infrastructure/{database,messaging,clients}      SQLAlchemy, Redis Streams, HTTP/SMTP/LDAP adapters
  config/settings.py                               bootstrap env validation
migrations/                                        forward-only SQL (python -m tenant_db.migrate)
tests/{unit,integration,contract}
```

## Run locally

```bash
make install SERVICE=procurement-service            # from the repo root: shared packages + this service
cp services/procurement-service/.env.example services/procurement-service/.env   # fill in secrets
python -m tenant_db.migrate --dir services/procurement-service/migrations
cd services/procurement-service && uvicorn src.main:create_app --factory --port 8004
```

## Test

```bash
make test SERVICE=procurement-service   # needs a local PostgreSQL (TEST_ADMIN_DATABASE_URL), Redis is faked
```

## Environment

See [.env.example](.env.example). Every variable is a bootstrap secret or infrastructure endpoint;
no operational path, URL or mail server is hardcoded in the source.
