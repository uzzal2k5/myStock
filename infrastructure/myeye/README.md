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

## Podman / Docker compose

```bash
make myeye-up     # myStock + myEye; fills the MYEYE_* secrets in .env on first run
make myeye-admin  # prints the console sign-in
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

Set `MYEYE_FALLBACK_WEBHOOK_URL` to a webhook outside the stack (for example a phone-paging
service) so that `MyEyeDown` and the always-firing `Watchdog` still reach someone when myEye
itself is down.

## Kubernetes

1. Install the operators and charts into namespace `myeye`:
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
