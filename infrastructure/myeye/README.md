# myEye: monitoring and operations for myStock

myEye is the single place to see whether myStock is healthy, why it is not, and to act on it.
It runs next to myStock on Podman/Docker compose and on Kubernetes, from the same rules,
dashboards and alert routing.

```
               ┌───────────────── myEye console (myeye-service :8008) ─────────────────┐
 operators ──▶ │ status · health checks · incidents · SLA · alerts · logs · actions · audit │
               └──┬──────────────┬─────────────┬──────────────┬──────────────┬─────────┘
                  │ probes       │ PromQL      │ silences     │ LogQL        │ restart / redeploy
                  ▼              ▼             ▼              ▼              ▼
          myStock services   Prometheus ◀─ Alertmanager    Loki ◀── Alloy   Podman socket /
          PostgreSQL, Redis   ▲  │  rules    │  webhook ──▶ myEye  (logs)   Kubernetes API
          Elasticsearch       │  └──────────▶┘  (incidents + channels)
                              │ scrapes
     /metrics of every service, node-exporter, cAdvisor / podman-exporter, kube-state-metrics,
     postgres-exporter, redis_exporter, elasticsearch-exporter, blackbox (HTTP/TCP probes)
```

| Requirement | Where it lives |
| --- | --- |
| Containers, pods, nodes, namespaces (CPU, memory, disk, network, restarts) | podman-exporter or cAdvisor + node-exporter (compose); kube-state-metrics, kubelet/cAdvisor, node-exporter (Kubernetes). Rules: `containers.rules.yml`, `kubernetes.rules.yml`, `host.rules.yml`. Grafana "myEye / Containers" |
| PostgreSQL: availability, connections, queries, replication, storage | postgres-exporter (role `myeye_monitor`, `pg_monitor` only) + myEye probe. `postgres.rules.yml`, Grafana "myEye / PostgreSQL" |
| Elasticsearch: cluster health, nodes, shards, indexing, search latency, disk, JVM | elasticsearch-exporter + myEye probe. `elasticsearch.rules.yml`, Grafana "myEye / Elasticsearch" |
| Redis: memory, clients, hit ratio, evictions, replication | redis_exporter + myEye probe. `redis.rules.yml`, Grafana "myEye / Redis" |
| Application health, API availability, latency, error rate, dependencies | `/metrics` of every service (`http_requests_total`, `http_request_duration_seconds`), blackbox probes, myEye health checks with a dependency map. `application.rules.yml` |
| Dashboard: real-time status, utilisation, history | myEye console Overview + component pages; Grafana dashboards for deep dives |
| Alerting with configurable thresholds | Alert rules compare against `myeye:threshold{key=...}`, which comes from the thresholds operators edit in myEye (Alerts → Thresholds) with built-in defaults as fallback. Alertmanager → myEye webhook → email, Slack, Teams, generic webhook channels |
| Logs: collection, search, filter, correlation | Alloy ships every container/pod log to Loki with `service` and `level` labels; myEye Logs page searches by service, level, text and correlation ID; error spikes alert from Loki's ruler |
| Service management | Restart / redeploy / scale (Kubernetes) and restart (Podman) from the console: operator role or higher, only the actions each component allows, typed confirmation, mandatory reason, cooldown, audit trail |
| Availability, incidents, downtime, SLA | myEye opens incidents from failed probes and alerts, records downtime, excludes maintenance windows, and produces SLA reports (JSON/CSV) |

## Access control

myEye has its own operator accounts, separate from myStock tenants (an outage of identity-service
must not lock operators out).

| Role | Can |
| --- | --- |
| viewer | read status, incidents, SLA reports, alerts |
| operator | + logs (they can hold personal data), health checks, incident handling, silences, maintenance windows, restart/redeploy/scale |
| admin | + thresholds, notification channels, operator accounts, audit log |

Passwords are bcrypt-hashed, accounts lock after repeated failures, sessions are short JWTs in
an httpOnly SameSite=Strict cookie and are revoked immediately on password change, role change
or deactivation. Every write is recorded in an append-only audit log (database triggers reject
UPDATE and DELETE).

## Independence from myStock

myStock must keep working when myEye is down, crashing, restarting or misbehaving, so the two are
separate systems that only meet at read-only observation points:

| Level | How it is isolated |
| --- | --- |
| Application | myEye has its own database, its own operator accounts and its own SMTP setting. myStock has no code path to myEye: it only exposes `/metrics` and health endpoints, which work whether anyone scrapes them or not. |
| Deployment | Compose: two projects (`mystock` in `docker-compose.yml`, `myeye` in `docker-compose.myeye.yml`); `make up/down` and `make myeye-up/down/restart` never touch the other. Kubernetes: separate namespace and kustomization (`infrastructure/myeye/kubernetes`), installed and upgraded on their own. |
| Network | myEye has its own network `myeye`. Only probes, scrapers and exporters also join myStock's network `mystock`, which myEye uses as external and never recreates or removes. On Kubernetes myStock only allows ingress from namespace `myeye`; myStock has no egress to it. |
| Data stores | No shared database or volume. On myStock's PostgreSQL myEye has one read-only login (`pg_monitor`) capped at 5 connections, 5 s per statement and 10 s idle-in-transaction. Redis and Elasticsearch are only read (PING/INFO, cluster health). |
| Resources | Every myEye container has CPU, memory and PID limits, a quarter of myStock's CPU weight and a positive OOM score (killed first under memory pressure), and rotated logs. On Kubernetes every myEye pod has limits, the `myeye-monitoring` PriorityClass (below myStock, never preempts) and the namespace has a ResourceQuota and LimitRange (`kubernetes/isolation.yaml`). |
| Failure handling | Probes and exporters have short timeouts; myEye's readiness only checks its own database, so it stays up and reports myStock as down. myEye is watched separately: Prometheus scrapes it, `MyEyeDown` fires, and the optional fallback webhook pages even when myEye is gone. |

`scripts/myeye-isolation-check.py` (CI and `make myeye-check`) fails the build if a change couples
them, for example a myStock `depends_on` on a myEye service, a myEye service without limits, or a
myEye workload without the low priority. `make myeye-isolation-test` proves it on a running stack:
it stops myEye, kills it, makes it burn all CPU and more memory than its limit, and restarts
myStock, checking each time that myStock keeps answering quickly and that the other side is untouched.

## Podman / Docker compose

```bash
make up           # myStock (unchanged)
make myeye-up     # myEye, its own project; fills the MYEYE_* secrets in .env on first run
make myeye-admin  # prints the console sign-in
make myeye-down   # stops myEye only; myStock keeps running
```

| URL | What |
| --- | --- |
| http://localhost:8008 | myEye console |
| http://localhost:3001 | Grafana (user `admin`, password `GRAFANA_ADMIN_PASSWORD` in `.env`) |
| http://localhost:9090, :9093 | Prometheus, Alertmanager (bound to 127.0.0.1) |

`scripts/myeye-env.sh` finds the Podman socket (rootful `/run/podman/podman.sock` or rootless
`$XDG_RUNTIME_DIR/podman/podman.sock`; enable it with `systemctl --user enable --now podman.socket`)
and falls back to Docker's. Container metrics come from podman-exporter (profile `podman`) or
cAdvisor (profile `docker`), chosen from `CONTAINER_ENGINE`. The PostgreSQL monitoring role is
created by `init-databases.sql` on a new volume; on an existing one run `make myeye-db-role`.

Upgrading from the first version (where myEye shared myStock's compose project): run
`make down` once before `make up` (myStock's network is now named `mystock`), then remove the old
myEye containers with `docker compose -p mystock down --remove-orphans` or the Podman equivalent.
myEye's volumes now belong to the `myeye` project, so it starts with fresh history.

Set `MYEYE_FALLBACK_WEBHOOK_URL` to a webhook outside the stack (for example a phone-paging
service) so that `MyEyeDown` and the always-firing `Watchdog` still reach someone when myEye
itself is down.

## Kubernetes

1. Install the operators and charts into namespace `myeye` (the PriorityClass and quota in
   `isolation.yaml` come with step 3; apply it first if the charts are installed before):
   * [CloudNativePG](https://cloudnative-pg.io) (myEye's own HA PostgreSQL, `myeye-db.yaml`)
   * `kube-prometheus-stack` with `helm/kube-prometheus-stack.values.yaml` (2 Prometheus, 3 Alertmanager, 2 Grafana)
   * `grafana/loki` with `helm/loki.values.yaml` (simple scalable, S3) and `grafana/alloy` with `helm/alloy.values.yaml`
2. Create the Secrets listed in `kubernetes/secret.example.yaml` (sealed-secrets or external-secrets).
3. `kubectl apply -k infrastructure/myeye/kubernetes`

myEye runs two replicas; only the one holding a PostgreSQL advisory lock runs the probe
scheduler, and the other takes over within one probe interval. Its ServiceAccount may only
read workloads in namespace `mystock`, delete pods (restart) and patch deployments
(redeploy, scale): no secrets, no exec, no other namespace. `network-policies.yaml` denies
everything else. Edit the Ingress host and TLS in `myeye-service.yaml`.

## Changing the configuration

| To change | Edit | Then |
| --- | --- | --- |
| Monitored components, probes, allowed actions | `components.yaml` (compose) / `kubernetes/components.yaml` | restart myeye-service; `make myeye-dashboards` for Kubernetes |
| Alert rules | `prometheus/rules/*.rules.yml` (+ tests in `prometheus/tests`) | `make myeye-dashboards myeye-check` |
| Thresholds | myEye console → Alerts → Thresholds (no restart) | defaults in `services/myeye-service/app/models/thresholds.py` and `thresholds.rules.yml` |
| Dashboards | `scripts/myeye-dashboards.py` (JSON is generated) | `make myeye-dashboards` |

`make myeye-check` runs promtool (rules, rule unit tests, config), amtool, Loki's config
check and Alloy's formatter in containers, and checks that the generated files are current.
CI runs the same checks plus `kustomize build | kubeconform`.
