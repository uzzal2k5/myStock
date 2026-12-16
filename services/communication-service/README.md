# Communication Service

Integrated mailbox: compose with attachments over the tenant's dynamic SMTP settings, IMAP inbox sync (blocking calls run in `asyncio.to_thread`), reply threading and record linking. `python -m src.worker` runs the task-notification consumer and the expiration alert scanner (24h Redis dedup lock).

- **Port:** 8006
- **Base path:** `/api/v1/communications` (OpenAPI at `/api/v1/communications/openapi.json`, docs at `/api/v1/communications/docs`)
- **Database:** `communication_db` (own logical database; tables: email_communications), RLS forced on every tenant table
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
make install SERVICE=communication-service            # from the repo root: shared packages + this service
cp services/communication-service/.env.example services/communication-service/.env   # fill in secrets
python -m tenant_db.migrate --dir services/communication-service/migrations
cd services/communication-service && uvicorn src.main:create_app --factory --port 8006
```

## Worker

```bash
python -m src.worker
```

## Test

```bash
make test SERVICE=communication-service   # needs a local PostgreSQL (TEST_ADMIN_DATABASE_URL), Redis is faked
```

## Environment

See [.env.example](.env.example). Every variable is a bootstrap secret or infrastructure endpoint;
no operational path, URL or mail server is hardcoded in the source.
