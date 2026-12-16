# Core Inventory Service

VMs, hardware and laptops (with assignment history), software licenses and SaaS subscriptions (license keys encrypted at rest), domains and SSL/TLS certificates, and the expiring-items report. Maintains Redis dashboard counters and publishes `asset.changed` events for search.

- **Port:** 8002
- **Base path:** `/api/v1/inventory` (OpenAPI at `/api/v1/inventory/openapi.json`, docs at `/api/v1/inventory/docs`)
- **Database:** `inventory_db` (own logical database; tables: virtual_machines, hardware_assets, hardware_assignments, licenses_subscriptions, domains_certificates), RLS forced on every tenant table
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
make install SERVICE=inventory-service            # from the repo root: shared packages + this service
cp services/inventory-service/.env.example services/inventory-service/.env   # fill in secrets
python -m tenant_db.migrate --dir services/inventory-service/migrations
cd services/inventory-service && uvicorn src.main:create_app --factory --port 8002
```

## Test

```bash
make test SERVICE=inventory-service   # needs a local PostgreSQL (TEST_ADMIN_DATABASE_URL), Redis is faked
```

## Environment

See [.env.example](.env.example). Every variable is a bootstrap secret or infrastructure endpoint;
no operational path, URL or mail server is hardcoded in the source.
