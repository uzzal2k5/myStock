# myStock

myStock is a multi-tenant IT asset and inventory SaaS.

A database-per-service platform for tracking VMs, hardware and laptops, software
licenses and subscriptions, domains and SSL certificates, credentials, procurement
(PR/PO), tasks, meetings and email, with strict tenant isolation and role-based access.

Built from the four reference documents: the API Interface Control Document, the Master
Blueprint v1.1, the SRS/SOW v1.0 and the microservices monorepo structure.

## Layout

```
myStock/
├── services/
│   ├── identity-service/        8001  tenants, users, roles, login (local/AD/LDAP/OIDC), JWT
│   ├── inventory-service/       8002  VMs, hardware/laptops + assignment lifecycle, licenses, domains/SSL
│   ├── vault-service/           8003  credential vault (envelope encryption, audited reveal)
│   ├── procurement-service/     8004  PR/PO workflow, quote uploads, PO → hardware conversion
│   ├── operations-service/      8005  dashboard summary, tasks, meetings → tasks
│   ├── communication-service/   8006  SMTP/IMAP mailbox, task notifications, expiry alerts (+ worker)
│   ├── system-search-gateway/   8007  per-tenant dynamic settings, global search (+ indexer)
│   └── web-frontend/            3000  Node.js Express + EJS backend-for-frontend
├── packages/                    shared Python libraries used by every service
│   ├── common-errors/  logger/  telemetry/  event-bus/
│   └── tenant-auth/  tenant-db/  dynamic-config/
├── contracts/                   OpenAPI (generated), event JSON Schemas, inventory proto
├── infrastructure/
│   ├── docker/                  init SQL for per-service databases and roles
│   ├── kubernetes/              kustomize manifests (migrate initContainers, HPAs, network policies)
│   └── terraform/               AWS skeleton (VPC, EKS, RDS, ElastiCache, OpenSearch, KMS)
├── scripts/                     compose (Podman/Docker), setup-local, generate-contracts, check-hardcoding
├── .github/workflows/           path-filtered CI per service + quality gates
├── docker-compose.yml           compose file used by Podman (default) or Docker
└── Makefile
```

Every service uses the same `app/` layout:

```
services/<python-service>/app/
  models/      domain entities, value objects, events; models/db/ = SQLAlchemy tables
  schemas/     Pydantic request/response models
  services/    business logic, repositories, messaging, external clients, event consumers
  routes/      FastAPI routers and their handlers
  core/        settings, database session, dependency wiring
  main.py      app factory; worker.py for background workers

services/web-frontend/app/
  models/  services/  routes/  core/  templates/ (EJS)  static/ (CSS, JS)
```

## How tenancy and access control work

* **JWT** (HS256) carries `sub`, `tenant_id`, `role`, flattened `permissions`
  (`module:action`) and a permission version. Every request must send
  `X-Tenant-ID`, and it must match the token.
* **Immediate revocation**: changing a user's role, deactivating them or editing a role
  bumps `tenant:{tid}:user:{uid}:perm_v` in Redis; older tokens fail at once. If the key
  is missing the request is refused (fail closed).
* **Row-level security**: every tenant table has `FORCE ROW LEVEL SECURITY` with
  `tenant_id = current_setting('app.current_tenant')`, set per transaction. Services
  connect as non-superuser roles without `BYPASSRLS`, so a missing filter in code still
  cannot leak rows. Tables are distributed by `tenant_id` when Citus is present.
* **Service-to-service** calls use `/internal/v1/*` with `X-Internal-Token`;
  tenant onboarding uses `X-Platform-Admin-Key`.
* **Zero hardcoding**: SMTP/IMAP, AD/LDAP, SSO and storage paths are per-tenant settings
  held by the System gateway (secrets Fernet-encrypted) and read through
  `DynamicConfigManager` with a Redis cache. `scripts/check-hardcoding.py` runs in CI.

## Quick start (Podman or Docker)

Podman is the default when it is installed; set `CONTAINER_ENGINE=docker` to force Docker.
With Podman you need `podman-compose` (`pip install podman-compose`) or Podman 4.7+ with
its built-in `podman compose`.

```bash
./scripts/setup-local.sh   # .env secrets, build, migrate, start the stack, create the default login
open http://localhost:3000 # sign in with the Tenant ID, Email and Password it prints
```

The last step of `setup-local.sh` (also `make local-account`) creates a default **local
development** tenant with a Tenant Admin, and prints its sign-in:

```
================ Local sign-in (development only) ================
  URL        http://localhost:3000
  Tenant ID  1b4e...-...
  Email      admin@example.com
  Password   Local-3f9a1c2b7d4e-Aa1!
==================================================================
```

It is idempotent: running it again finds the existing tenant and prints the same credentials,
which are kept in `.env` as `LOCAL_TENANT_ID`, `LOCAL_ADMIN_EMAIL` and `LOCAL_ADMIN_PASSWORD`.
The password is random per checkout. Override any default with an environment variable or a
line in `.env` before the first run:

| Variable | Default |
| --- | --- |
| `LOCAL_TENANT_NAME` | `Local Dev` |
| `LOCAL_TENANT_SUBDOMAIN` | `local` |
| `LOCAL_ADMIN_NAME` | `Local Admin` |
| `LOCAL_ADMIN_EMAIL` | `admin@example.com` |
| `LOCAL_ADMIN_PASSWORD` | random (12+ chars, upper, lower, digit, symbol) |
| `IDENTITY_URL` / `WEB_URL` | `http://localhost:8001` / `http://localhost:3000` |

`SKIP_LOCAL_ACCOUNT=1 ./scripts/setup-local.sh` only builds and migrates. To add more tenants,
call the onboarding API with the platform key:

```bash
curl -X POST localhost:8001/api/v1/identity/tenants \
  -H "X-Platform-Admin-Key: $(grep ^PLATFORM_ADMIN_KEY .env | cut -d= -f2)" \
  -H 'content-type: application/json' \
  -d '{"name":"Acme","subdomain":"acme","admin_full_name":"Acme Admin","admin_email":"admin@acme-corp.com","admin_password":"Change-me-123!"}'
```

`scripts/compose.sh` passes any arguments through, e.g. `./scripts/compose.sh ps` or
`./scripts/compose.sh logs -f inventory-service`. Mailpit (dev SMTP sink) runs at
http://localhost:8025.

Podman notes:

* Images are fully qualified (`docker.io/...`) and locally built images are tagged
  `localhost/<service>`, so no short-name registry configuration is needed.
* Bind mounts carry the `z` SELinux label, so they work on Fedora/RHEL hosts.
* Services wait for PostgreSQL and Redis health checks. Podman runs health checks with
  systemd timers; on a host without systemd (some WSL or container setups) they stay
  "starting". Run `podman healthcheck run mystock_citus_1` and
  `podman healthcheck run mystock_redis_1` once, then `make up` again.
* `HEALTHCHECK` lines in the Dockerfiles are ignored when Podman builds OCI images
  (a harmless warning); the compose file and Kubernetes probes cover health.

## Development

```bash
make install SERVICE=inventory-service   # shared packages + service, editable
make test SERVICE=inventory-service      # pytest, 85% coverage gate
make test-all                            # every service, packages and frontend
make contracts                           # regenerate contracts/openapi
make check-hardcoding
```

Integration tests use a real PostgreSQL (they create a throwaway database owned by a
non-superuser role so RLS is exercised). Point `TEST_ADMIN_DATABASE_URL` at a server
where you can create databases; Redis is faked.

## Security test coverage (SRS TC-SEC)

| SRS case | Where it is tested |
|---|---|
| TC-SEC-01 cross-tenant IDOR | `test_cross_tenant_header_spoofing_blocked`, `test_rbac_and_tenant_isolation` (each service), `test_cross_tenant_reveal_is_404`, `tenant-db` `test_rls_blocks_rows_without_or_with_other_tenant` |
| TC-SEC-02 RBAC escalation | `test_rbac*` in every service, `test_rbac_reveal_requires_permission` |
| TC-SEC-03 session revocation | `test_user_crud_rbac_and_revocation`, `test_role_change_revokes_tokens` |
| TC-SEC-04 LDAP / SQL injection | `test_ldap_dn_escaping_blocks_filter_injection`; all SQL is parameterised via SQLAlchemy |
| TC-SEC-05 vault ciphertext at rest | `test_ciphertext_at_rest_and_audit_immutable`, `test_secret_is_ciphertext_at_rest_and_in_internal_api`, `test_license_key_encrypted_and_seat_rules` |
| TC-SEC-06 upload path traversal | `test_upload_rejects_non_pdf_and_oversize`, `test_attachment_policy` (stored names are UUIDs) |
| TC-SEC-07 search tenant leak | `test_query_always_filters_tenant_and_never_uses_query_string`, `test_search_is_tenant_scoped` |

## Scope notes

* The monorepo document's sample services were mapped onto the seven domain services
  from the Blueprint. The "System & Search Gateway" is `system-search-gateway`.
* Services read tenant settings through the System gateway's internal API instead of
  a shared `tenant_settings` table, to keep database-per-service.
* Login takes the tenant from the `X-Tenant-ID` header. OIDC (Azure AD / Google) is
  implemented; SAML returns 501 for now.
