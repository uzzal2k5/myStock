# Credential Vault Service

Envelope-encrypted credentials (per-secret Fernet data key wrapped by a local master key or AWS KMS). List/get responses are always masked; `/reveal` requires `vault:reveal`, a reason, is rate limited, and writes an immutable audit row in the same transaction.

- **Port:** 8003
- **Base path:** `/api/v1/vault` (OpenAPI at `/api/v1/vault/openapi.json`, docs at `/api/v1/vault/docs`)
- **Database:** `vault_db` (own logical database; tables: credential_vault, vault_audit_logs (append-only)), RLS forced on every tenant table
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
make install SERVICE=vault-service            # from the repo root: shared packages + this service
cp services/vault-service/.env.example services/vault-service/.env   # fill in secrets
python -m tenant_db.migrate --dir services/vault-service/migrations
cd services/vault-service && uvicorn src.main:create_app --factory --port 8003
```

## Test

```bash
make test SERVICE=vault-service   # needs a local PostgreSQL (TEST_ADMIN_DATABASE_URL), Redis is faked
```

## Environment

See [.env.example](.env.example). Every variable is a bootstrap secret or infrastructure endpoint;
no operational path, URL or mail server is hardcoded in the source.
