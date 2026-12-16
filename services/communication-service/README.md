# Communication Service

Integrated mailbox: compose with attachments over the tenant's dynamic SMTP settings, IMAP inbox sync (blocking calls run in `asyncio.to_thread`), reply threading and record linking. `python -m app.worker` runs the task-notification consumer and the expiration alert scanner (24h Redis dedup lock).

- **Port:** 8006
- **Base path:** `/api/v1/communications` (OpenAPI at `/api/v1/communications/openapi.json`, docs at `/api/v1/communications/docs`)
- **Database:** `communication_db` (own logical database; tables: email_communications), RLS forced on every tenant table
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
make install SERVICE=communication-service            # from the repo root: shared packages + this service
cp services/communication-service/.env.example services/communication-service/.env   # fill in secrets
python -m tenant_db.migrate --dir services/communication-service/migrations
cd services/communication-service && uvicorn app.main:create_app --factory --port 8006
```

## Worker

```bash
python -m app.worker
```

## Test

```bash
make test SERVICE=communication-service   # needs a local PostgreSQL (TEST_ADMIN_DATABASE_URL), Redis is faked
```

## Environment

See [.env.example](.env.example). Every variable is a bootstrap secret or infrastructure endpoint;
no operational path, URL or mail server is hardcoded in the source.
