# Procurement Service

Purchase requisitions (PR), the purchase order (PO) raised for each one, their items, a full audit trail and Excel/PDF reports. Vendor quotes go to the tenant's dynamic `storage_paths.procurement_quotes_dir` (UUID file names, type sniffing); delivered POs convert to hardware assets through the inventory internal API (idempotent).

## Rules

- A PO only exists under a PR (`/requisitions/{pr_id}/purchase-order`), one PO per PR, and only once the PR is approved.
- PO raising date >= PR raising date: checked in the domain model and in the database (`ck_po_date_not_before_pr`, with the PR date carried through the composite foreign key `fk_po_requisition`).
- PR workflow: Draft → Submitted → Under Review → Approved / Rejected, Cancelled. PO workflow: Draft → Under Review → Approved → PO Issued → Partially Delivered → Completed, Cancelled (reopen to Draft). Allowed moves and the permission each needs are in `app/models/procurement_status.py`: `procurement:write` (submit, issue, deliveries), `procurement:review` (start review, send back), `procurement:approve` (approve, reject, cancel after approval).
- Item statuses follow the PO (issued → ordered, completed → delivered). Header and item description/quantity lock once the PR is decided; price, currency, remarks, item status and received quantity stay editable until the record is closed.
- "Raised by" defaults to the signed-in user; naming someone else needs `procurement:review` or `procurement:approve`, and the person is checked against the Identity Service user directory (`GET /internal/v1/users`).
- Every create, change, status change, item change, quote upload, conversion and report download is written to `procurement_audit_log` in the same transaction. `GET /audit` (Tenant Administrators) feeds the Settings audit log.
- Reports: `GET /reports/{summary|detailed}?format=xlsx|pdf` (same filters as the list) and `GET /requisitions/{pr_id}/report?format=pdf|xlsx`.

- **Port:** 8004
- **Base path:** `/api/v1/procurement` (OpenAPI at `/api/v1/procurement/openapi.json`, docs at `/api/v1/procurement/docs`)
- **Database:** `procurement_db` (own logical database; tables: purchase_requisitions, purchase_orders, procurement_items, procurement_audit_log; migration 002 moved the old procurement_records rows over and kept the table as procurement_records_legacy), RLS forced on every tenant table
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
make install SERVICE=procurement-service            # from the repo root: shared packages + this service
cp services/procurement-service/.env.example services/procurement-service/.env   # fill in secrets
python -m tenant_db.migrate --dir services/procurement-service/migrations
cd services/procurement-service && uvicorn app.main:create_app --factory --port 8004
```

## Test

```bash
make test SERVICE=procurement-service   # needs a local PostgreSQL (TEST_ADMIN_DATABASE_URL), Redis is faked
```

## Environment

See [.env.example](.env.example). Every variable is a bootstrap secret or infrastructure endpoint;
no operational path, URL or mail server is hardcoded in the source.
