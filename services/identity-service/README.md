# Identity & RBAC Service

Tenant onboarding (SuperAdmin), local/MS AD/OpenLDAP/OIDC SSO login, JWT issuance, refresh-token rotation, users and custom RBAC roles. Bumps the Redis `perm_v` on deactivation or role change so old tokens are rejected immediately.

- **Port:** 8001
- **Base path:** `/api/v1/identity` (OpenAPI at `/api/v1/identity/openapi.json`, docs at `/api/v1/identity/docs`)
- **Database:** `identity_db` (own logical database; tables: tenants, roles, users), RLS forced on every tenant table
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
make install SERVICE=identity-service            # from the repo root: shared packages + this service
cp services/identity-service/.env.example services/identity-service/.env   # fill in secrets
python -m tenant_db.migrate --dir services/identity-service/migrations
cd services/identity-service && uvicorn src.main:create_app --factory --port 8001
```

## Test

```bash
make test SERVICE=identity-service   # needs a local PostgreSQL (TEST_ADMIN_DATABASE_URL), Redis is faked
```

## Environment

See [.env.example](.env.example). Every variable is a bootstrap secret or infrastructure endpoint;
no operational path, URL or mail server is hardcoded in the source.
