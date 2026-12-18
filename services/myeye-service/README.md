# myEye Service

The myEye console and API: component status and health checks, incidents and downtime, SLA
reports, alerts and silences, configurable thresholds, log search, controlled service actions,
operator accounts (RBAC) and an append-only audit log. Stack overview and deployment:
[infrastructure/myeye/README.md](../../infrastructure/myeye/README.md).

- **Port:** 8008 (console at `/`, API under `/api/v1/myeye`, OpenAPI at `/api/v1/myeye/openapi.json`)
- **Database:** its own PostgreSQL database `myeye` (not tenant data, no RLS)
- **Health:** `/health/live`, `/health/ready`; Prometheus metrics at `/metrics`
  (`myeye_component_up`, `myeye_threshold`, `myeye_open_incidents`, `myeye_monitor_leader`, ...)

## Layout

```
app/
  models/      roles and permissions, component registry, threshold catalogue; models/db/ = tables
  schemas/     Pydantic request/response models
  services/    monitor (probe scheduler + leader election), probes, incidents, SLA, actions,
               orchestrators (kubernetes, podman), Prometheus/Alertmanager/Loki clients, notifications
  routes/      FastAPI routers
  core/        settings (MYEYE_*), security (passwords, tokens), dependency wiring
  static/      the console (no build step, no CDN: CSP is 'self' only)
  cli.py       python -m app.cli create-operator
migrations/    forward-only SQL (python -m tenant_db.migrate)
tests/{unit,integration}
```

## Run locally

```bash
make install SERVICE=myeye-service
cp services/myeye-service/.env.example services/myeye-service/.env   # fill in secrets
python -m tenant_db.migrate --dir services/myeye-service/migrations
cd services/myeye-service && uvicorn app.main:create_app --factory --port 8008
```

The first start creates the admin from `MYEYE_BOOTSTRAP_ADMIN_USERNAME`/`_PASSWORD` when no
operator exists. More operators: the Admin page, or
`python -m app.cli create-operator --username alice --role operator`.

## Tests

```bash
TEST_ADMIN_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres pytest
```

Integration tests run against a real PostgreSQL; Prometheus, Alertmanager, Loki, probes and the
orchestrator are faked. Coverage gate: 85%.
