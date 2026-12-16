# Operations Service

Real-time dashboard summary (all 13 metrics in one Redis pipeline), IT task tracker and meeting tracker with one-click action-item-to-task sync. Assignments publish `task.assigned`, which the Communication worker turns into SMTP notifications.

- **Port:** 8005
- **Base path:** `/api/v1/operations` (OpenAPI at `/api/v1/operations/openapi.json`, docs at `/api/v1/operations/docs`)
- **Database:** `operations_db` (own logical database; tables: tasks, meetings), RLS forced on every tenant table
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
migrations/          forward-only SQL (python -m tenant_db.migrate)
tests/{unit,integration,contract}
```

## Run locally

```bash
make install SERVICE=operations-service            # from the repo root: shared packages + this service
cp services/operations-service/.env.example services/operations-service/.env   # fill in secrets
python -m tenant_db.migrate --dir services/operations-service/migrations
cd services/operations-service && uvicorn app.main:create_app --factory --port 8005
```

## Test

```bash
make test SERVICE=operations-service   # needs a local PostgreSQL (TEST_ADMIN_DATABASE_URL), Redis is faked
```

## Environment

See [.env.example](.env.example). Every variable is a bootstrap secret or infrastructure endpoint;
no operational path, URL or mail server is hardcoded in the source.
