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
│   ├── myeye-service/           8008  myEye monitoring console: status, incidents, SLA, alerts, logs, actions
│   └── web-frontend/            3000  Node.js Express + EJS backend-for-frontend
├── packages/                    shared Python libraries used by every service
│   ├── common-errors/  logger/  telemetry/  event-bus/
│   └── tenant-auth/  tenant-db/  dynamic-config/
├── contracts/                   OpenAPI (generated), event JSON Schemas, inventory proto
├── infrastructure/
│   ├── docker/                  init SQL for per-service databases and roles
│   ├── kubernetes/              kustomize manifests (migrate initContainers, HPAs, network policies)
│   ├── myeye/                   monitoring stack: Prometheus rules, Alertmanager, Loki, Alloy, Grafana, k8s
│   └── terraform/               AWS skeleton (VPC, EKS, RDS, ElastiCache, OpenSearch, KMS)
├── scripts/                     compose (Podman/Docker), setup-local, generate-contracts, check-hardcoding
├── .github/workflows/           path-filtered CI per service + quality gates
├── docker-compose.yml           compose file used by Podman (default) or Docker
├── docker-compose.myeye.yml     myEye monitoring, a separate compose project (make myeye-up)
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

* **Tenant ID**: every tenant has a plain-text Tenant ID such as `acme-corp` (lowercase
  letters, digits and hyphens). People type it at sign-in and it is shown across the app.
  It never changes; the display name can. Internally each tenant also keeps a UUID that
  the databases use, and `X-Tenant-ID` accepts either form.
* **Tenant roles**: every user is a **Tenant Administrator** or a **Tenant User**.
  Administrators hold every permission plus `tenant:admin`, which no role can grant; it
  guards Active Directory, LDAP, SSO, global SMTP and IMAP settings, administrator
  assignments, the organisation name and the audit log. Tenant Users get the permissions
  of their assigned role. Only an administrator can create, promote, demote or edit an
  administrator, and a tenant always keeps at least one active administrator.
* **Audit log**: every change to users, roles, the tenant profile (identity
  `admin_audit_log`) and settings (system `config_audit_log`) is written in the same
  transaction as the change. Secret values are never recorded. Administrators see both
  on Settings › Audit log (`/settings/audit`, fed by `GET /api/v1/identity/audit`,
  `GET /api/v1/system/audit` and `GET /api/v1/procurement/audit`).
* **JWT** (HS256) carries `sub`, `tenant_id`, `tenant` (the Tenant ID), `tenant_role`,
  `role`, flattened `permissions` (`module:action`) and a permission version. Every
  request must send `X-Tenant-ID`, and it must match the token.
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
  AD, LDAP, SSO and SMTP keys are validated per field (`PUT /api/v1/system/settings/<category>`
  saves a whole form at once; an empty secret keeps the saved one).
* **Sign-in configuration** (Settings → Sign-in configuration, Tenant Administrators only):
  Microsoft Active Directory, LDAP and single sign-on (OpenID Connect) each have a panel,
  collapsed until opened. Only one method can be enabled per tenant: enabling one switches
  the others off (enforced by the System gateway in one transaction). **Test connection**
  checks the server or provider (directory reachable, service account bind, search base,
  permitted/administrator groups found, optional test user and their groups; for OIDC each
  endpoint answers and the client ID and secret are accepted). Saving with **Enable** ticked
  runs the same test and refuses to enable a configuration that fails it
  (`GET /api/v1/identity/sign-in`, `POST /sign-in/{ad|ldap|sso}/test`, `PUT /sign-in/{method}`).
* **Group-based access (AD/LDAP)**: only members of the permitted group (by CN) may sign in;
  members of the administrator group become Tenant Administrators; the group-to-role
  mapping gives Tenant Users their role. Groups come from `memberOf` and, with a group
  search base, from group membership searches (nested groups in AD). Access is re-synced on
  every sign-in and older tokens are revoked when it changes. Members of the configured
  groups get a myStock account on their first sign-in; anyone else (and every SSO user)
  needs an account a Tenant Administrator created first. There is no separate
  "create users on first sign-in" option.
* **Local sign-in and break-glass**: once a method is enabled, regular users can no longer
  sign in or refresh with a portal password; their portal account moves to the directory
  or SSO on first external sign-in. Local Tenant Administrators always keep password
  sign-in, the last active local administrator cannot be demoted or deactivated, and if
  the settings service is unreachable only local administrators get in. The sign-in page
  asks `GET /login/methods?tenant=` and shows "Sign in with …" for SSO, with the portal
  password folded away for administrators.
* **Sign-in audit trail**: configuration saves, tests, blocked enables, automatic
  switch-offs, failed sign-ins (method, reason, client IP), users created at sign-in and
  access synced from directory groups all appear in the audit log.
* **SMTP**: the tenant's global SMTP server sends everything by default. When an
  administrator turns on `smtp.allow_user_override`, each user can save their own server
  under Settings → My SMTP server (`/api/v1/system/me/smtp`); mail they send from the
  mailbox then uses it, while alerts and notifications keep using the global server.

## Quick start (Podman or Docker)

Podman is the default when it is installed; set `CONTAINER_ENGINE=docker` to force Docker.
With Podman you need `podman-compose` (`pip install podman-compose`) or Podman 4.7+ with
its built-in `podman compose`.

```bash
./scripts/setup-local.sh   # .env secrets, build, migrate, start the stack, create the default login
open http://localhost:3000 # sign in with the Tenant ID, Email and Password it prints
```

The last step of `setup-local.sh` (also `make local-account`) creates a default **local
development** tenant with a Tenant Administrator, and prints its sign-in:

```
================ Local sign-in (development only) ================
  URL        http://localhost:3000
  Tenant ID  local-dev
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
| `LOCAL_TENANT_ID` | `local-dev` (an older `.env` with a UUID here keeps its `LOCAL_TENANT_SUBDOMAIN`) |
| `LOCAL_ADMIN_NAME` | `Local Admin` |
| `LOCAL_ADMIN_EMAIL` | `admin@example.com` |
| `LOCAL_ADMIN_PASSWORD` | random (12+ chars, upper, lower, digit, symbol) |
| `IDENTITY_URL` / `WEB_URL` | `http://localhost:8001` / `http://localhost:3000` |

`SKIP_LOCAL_ACCOUNT=1 ./scripts/setup-local.sh` only builds and migrates. To add more tenants,
call the onboarding API with the platform key (`slug` is the Tenant ID; leave it out to
derive it from the name):

```bash
curl -X POST localhost:8001/api/v1/identity/tenants \
  -H "X-Platform-Admin-Key: $(grep ^PLATFORM_ADMIN_KEY .env | cut -d= -f2)" \
  -H 'content-type: application/json' \
  -d '{"name":"Acme Corp","slug":"acme-corp","admin_full_name":"Acme Admin","admin_email":"admin@acme-corp.com","admin_password":"Change-me-123!"}'
```

`scripts/compose.sh` passes any arguments through, e.g. `./scripts/compose.sh ps` or
`./scripts/compose.sh logs -f inventory-service`. Mailpit (dev SMTP sink) runs at
http://localhost:8025.

Database UI: [pgweb](https://github.com/sosedoff/pgweb) runs at http://localhost:8081 and opens
`inventory_db` (`PGWEB_DEFAULT_DB`); every other database (identity_db, vault_db, ...) is in its
database menu. `make pgweb` prints the sign-in. It connects as the PostgreSQL superuser, which
bypasses tenant row-level security, so it listens on 127.0.0.1 only and is password protected.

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
* **Memory.** On macOS and Windows, Podman runs containers in a VM that defaults to 2 GiB,
  which is too small: the kernel kills the biggest container, usually with
  `Elasticsearch exited unexpectedly, with exit code 137`. myStock needs about 6 GiB, plus
  2 GiB with myEye. `make up` and `make myeye-up` warn when it is lower. Fix it with
  `podman machine stop && podman machine set --memory 8192 && podman machine start`
  (Docker Desktop: Settings > Resources > Memory). Elasticsearch itself is capped by
  `ES_HEAP` (512m) and `ES_MEM_LIMIT` (1536m) in `.env`.

## Monitoring (myEye)

myEye watches every myStock component (services, PostgreSQL/Citus, Redis, Elasticsearch,
containers or pods, hosts), opens incidents and reports SLA, routes alerts with configurable
thresholds, searches logs, and lets operators restart or redeploy a failed component with
RBAC and an audit trail. It is Prometheus, Alertmanager, Loki, Alloy and Grafana plus the
myEye console (`services/myeye-service`).

myEye is a separate system: its own compose project, network, database and resource limits.
myStock keeps running if myEye is stopped, crashes or misbehaves (`make myeye-isolation-test`
proves it on a running stack).

```bash
make myeye-up      # start myEye (independent of make up): console http://localhost:8008, Grafana http://localhost:3001
make myeye-admin   # prints the console sign-in
make myeye-pgweb   # prints the sign-in of pgweb for myEye's own database, http://localhost:8082
make myeye-down    # stop myEye only
```

Kubernetes manifests, Helm values and how to change rules, thresholds and dashboards:
[infrastructure/myeye/README.md](infrastructure/myeye/README.md).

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
* Login takes the Tenant ID in the body (`{"tenant": "acme-corp", ...}`); the
  `X-Tenant-ID` header still works. OIDC (Azure AD / Google / Okta / any OIDC provider,
  one per tenant) is implemented; SAML returns 501 for now. AD/LDAP sign-in binds directly with a DN
  template, or binds a read-only service account, searches for the user and binds as them.
* Upgrading: identity migration `002` renames `tenants.subdomain` to `slug` (existing
  subdomains become the Tenant IDs), makes holders of the old built-in `Tenant_Admin` role
  Tenant Administrators and everyone else Tenant Users, and renames the built-in roles to
  "Tenant Administrator" and "Tenant User". Run `make local-account` once after migrating
  to update `LOCAL_TENANT_ID` in `.env`. System migration `003` keeps one SSO provider per
  tenant (the enabled one, as plain `auth_sso` keys plus `provider`) and leaves at most one
  sign-in method enabled (AD, then LDAP, then SSO). Migration `004` removes the old
  `jit_provision` / `default_role_id` sign-in settings.
