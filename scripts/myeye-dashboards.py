#!/usr/bin/env python3
"""Generates the myEye Grafana dashboards (infrastructure/myeye/grafana/dashboards/*.json).

    python3 scripts/myeye-dashboards.py          # rewrite the JSON files
    python3 scripts/myeye-dashboards.py --check  # exit 1 when the committed files are out of date

Dashboards are code: edit this file, not the JSON. Datasource UIDs match grafana/provisioning.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "infrastructure" / "myeye" / "grafana" / "dashboards"
PROM = {"type": "prometheus", "uid": "prometheus"}
LOKI = {"type": "loki", "uid": "loki"}


class Board:
    def __init__(self, uid: str, title: str, description: str, tags: list[str], variables: list[dict] | None = None):
        self.uid, self.title, self.description, self.tags = uid, title, description, tags
        self.variables = variables or []
        self.panels: list[dict] = []
        self.y = 0
        self.x = 0
        self.row_h = 0
        self.next_id = 1

    def _place(self, w: int, h: int) -> dict:
        if self.x + w > 24:
            self.x, self.y, self.row_h = 0, self.y + self.row_h, 0
        pos = {"x": self.x, "y": self.y, "w": w, "h": h}
        self.x += w
        self.row_h = max(self.row_h, h)
        return pos

    def row(self, title: str) -> None:
        if self.x:
            self.x, self.y, self.row_h = 0, self.y + self.row_h, 0
        self.panels.append({"id": self.next_id, "type": "row", "title": title, "collapsed": False,
                            "gridPos": {"x": 0, "y": self.y, "w": 24, "h": 1}, "panels": []})
        self.next_id += 1
        self.y += 1

    def add(self, panel: dict, w: int, h: int) -> None:
        panel["id"] = self.next_id
        panel["gridPos"] = self._place(w, h)
        self.next_id += 1
        self.panels.append(panel)

    def json(self) -> dict:
        return {
            "uid": self.uid, "title": self.title, "description": self.description, "tags": ["myeye", *self.tags],
            "editable": False, "graphTooltip": 1, "refresh": "30s", "schemaVersion": 39, "version": 1,
            "time": {"from": "now-6h", "to": "now"}, "timezone": "browser",
            "templating": {"list": self.variables}, "annotations": {"list": []},
            "links": [{"title": "myEye dashboards", "type": "dashboards", "tags": ["myeye"], "asDropdown": True}],
            "panels": self.panels,
        }


def target(expr: str, legend: str = "", ds: dict = PROM, instant: bool = False) -> dict:
    t = {"datasource": ds, "expr": expr, "legendFormat": legend, "refId": "A"}
    if instant:
        t["instant"], t["range"] = True, False
    return t


def _targets(exprs) -> list[dict]:
    out = []
    for i, e in enumerate(exprs if isinstance(exprs, list) else [exprs]):
        t = target(*e) if isinstance(e, tuple) else target(e)
        t["refId"] = chr(65 + i)
        out.append(t)
    return out


def ts(title: str, exprs, unit: str = "short", desc: str = "", stack: bool = False, ds: dict = PROM,
       thresholds: list[tuple[str, float | None]] | None = None, legend: str = "") -> dict:
    if isinstance(exprs, str):
        exprs = [(exprs, legend)]
    custom = {"lineWidth": 1, "fillOpacity": 12, "showPoints": "never", "spanNulls": True}
    if stack:
        custom["stacking"] = {"mode": "normal"}
    targets = _targets(exprs)
    for t in targets:
        t["datasource"] = ds
    return {"type": "timeseries", "title": title, "description": desc, "datasource": ds, "targets": targets,
            "fieldConfig": {"defaults": {"unit": unit, "custom": custom, "thresholds": _thr(thresholds)},
                            "overrides": []},
            "options": {"legend": {"displayMode": "table", "placement": "bottom", "calcs": ["lastNotNull", "max"]},
                        "tooltip": {"mode": "multi", "sort": "desc"}}}


def _thr(steps: list[tuple[str, float | None]] | None) -> dict:
    steps = steps or [("green", None)]
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for c, v in steps]}


def stat(title: str, expr: str, unit: str = "short", desc: str = "", thresholds=None, mappings=None,
         legend: str = "", color_mode: str = "background") -> dict:
    return {"type": "stat", "title": title, "description": desc, "datasource": PROM,
            "targets": [target(expr, legend, instant=True)],
            "fieldConfig": {"defaults": {"unit": unit, "thresholds": _thr(thresholds), "mappings": mappings or []},
                            "overrides": []},
            "options": {"colorMode": color_mode, "graphMode": "none",
                        "textMode": "value_and_name" if legend else "value",
                        "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                        "justifyMode": "auto", "orientation": "auto"}}


def gauge(title: str, expr: str, unit: str = "percent", thresholds=None, legend: str = "") -> dict:
    return {"type": "gauge", "title": title, "datasource": PROM, "targets": [target(expr, legend, instant=True)],
            "fieldConfig": {"defaults": {"unit": unit, "min": 0, "max": 100,
                                         "thresholds": _thr(thresholds or [("green", None), ("orange", 75),
                                                                           ("red", 90)])}, "overrides": []},
            "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}}}


def table(title: str, exprs, desc: str = "", overrides=None) -> dict:
    targets = _targets(exprs)
    for t in targets:
        t["instant"], t["range"], t["format"] = True, False, "table"
    return {"type": "table", "title": title, "description": desc, "datasource": PROM, "targets": targets,
            "transformations": [{"id": "merge"}, {"id": "organize", "options": {"excludeByName": {"Time": True}}}],
            "fieldConfig": {"defaults": {}, "overrides": overrides or []},
            "options": {"showHeader": True, "cellHeight": "sm"}}


def logs(title: str, expr: str) -> dict:
    return {"type": "logs", "title": title, "datasource": LOKI, "targets": [target(expr, ds=LOKI)],
            "options": {"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending",
                        "enableLogDetails": True, "dedupStrategy": "none", "prettifyLogMessage": False}}


STATUS_MAP = [{"type": "value", "options": {
    "1": {"text": "UP", "color": "green"}, "0.5": {"text": "DEGRADED", "color": "orange"},
    "0": {"text": "DOWN", "color": "red"}, "-1": {"text": "UNKNOWN", "color": "gray"}}}]
UP_MAP = [{"type": "value", "options": {"1": {"text": "UP", "color": "green"}, "0": {"text": "DOWN", "color": "red"}}}]


def var_query(name: str, label: str, query: str, multi: bool = True, include_all: bool = True,
              ds: dict = PROM) -> dict:
    return {"name": name, "label": label, "type": "query", "datasource": ds, "query": query, "refresh": 2,
            "multi": multi, "includeAll": include_all, "allValue": ".*", "current": {}, "sort": 1}


# ------------------------------------------------------------------------------------------------
def overview() -> Board:
    b = Board("myeye-overview", "myEye · Overview",
              "Real-time health of every myStock component, open alerts, API and resource trends.", ["overview"])
    b.row("Component health")
    b.add(stat("Components down", 'count(myeye_component_status == 0) or vector(0)',
               thresholds=[("green", None), ("red", 1)]), 4, 4)
    b.add(stat("Degraded", 'count(myeye_component_status == 0.5) or vector(0)',
               thresholds=[("green", None), ("orange", 1)]), 4, 4)
    b.add(stat("Open incidents", 'sum(myeye_open_incidents)', thresholds=[("green", None), ("orange", 1)]), 4, 4)
    b.add(stat("Critical alerts firing", 'count(ALERTS{alertstate="firing", severity="critical"}) or vector(0)',
               thresholds=[("green", None), ("red", 1)]), 4, 4)
    b.add(stat("Warnings firing", 'count(ALERTS{alertstate="firing", severity="warning"}) or vector(0)',
               thresholds=[("green", None), ("orange", 1)]), 4, 4)
    b.add(stat("Scrape targets down", 'count(up == 0) or vector(0)', thresholds=[("green", None), ("orange", 1)]),
          4, 4)
    b.add(stat("Status", 'max by (component) (myeye_component_status)', legend="{{component}}",
               mappings=STATUS_MAP, thresholds=[("red", None), ("orange", 0.5), ("green", 1)]), 24, 6)
    b.add({**ts("Status history", 'max by (component) (myeye_component_status)', legend="{{component}}"),
           "type": "state-timeline",
           "fieldConfig": {"defaults": {"mappings": STATUS_MAP, "thresholds": _thr([("red", None), ("orange", 0.5),
                                                                                    ("green", 1)])},
                           "overrides": []},
           "options": {"showValue": "never", "mergeValues": True, "rowHeight": 0.8}}, 24, 9)
    b.add(table("Availability (myEye health checks)", [
        ('100 * avg_over_time(myeye_component_up[24h])', "24h"),
        ('100 * avg_over_time(myeye_component_up[7d])', "7d"),
        ('100 * avg_over_time(myeye_component_up[30d])', "30d")],
        overrides=[{"matcher": {"id": "byRegexp", "options": "Value.*"},
                    "properties": [{"id": "unit", "value": "percent"}, {"id": "decimals", "value": 3}]}]), 12, 9)
    b.add(ts("Health-check latency", 'myeye_probe_latency_seconds', "s", legend="{{component}}"), 12, 9)
    b.row("Application")
    b.add(ts("Requests / s", 'service:http_requests:rate5m', "reqps", legend="{{service}}"), 8, 8)
    b.add(ts("Server errors %", 'service:http_error_ratio:percent5m', "percent", legend="{{service}}"), 8, 8)
    b.add(ts("p95 latency", 'service:http_latency:p95_5m', "s", legend="{{service}}"), 8, 8)
    b.row("Infrastructure")
    b.add(ts("Host CPU %", '100 * (1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m])))',
             "percent", legend="{{instance}}"), 8, 8)
    b.add(ts("Host memory %", '100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)',
             "percent", legend="{{instance}}"), 8, 8)
    b.add(ts("Disk used %", '100 * (1 - node_filesystem_avail_bytes{fstype!~"tmpfs|overlay|squashfs"} / '
                            'node_filesystem_size_bytes{fstype!~"tmpfs|overlay|squashfs"})',
             "percent", legend="{{instance}} {{mountpoint}}"), 8, 8)
    b.row("Alerts")
    b.add({"type": "alertlist", "title": "Firing alerts", "datasource": {"type": "alertmanager",
                                                                         "uid": "alertmanager"},
           "options": {"alertListOptions": {"stateFilter": {"firing": True, "pending": True}},
                       "datasource": "Alertmanager", "groupMode": "default", "maxItems": 50,
                       "sortOrder": 1, "viewMode": "list"}}, 24, 8)
    return b


def containers() -> Board:
    b = Board("myeye-containers", "myEye · Containers & Kubernetes",
              "Every container, pod, deployment, namespace and node: CPU, memory, network, restarts.",
              ["containers", "kubernetes"],
              [var_query("namespace", "Namespace", 'label_values(kube_pod_info, namespace)')])
    b.row("Podman / Docker containers")
    b.add(ts("CPU (cores)", 'sum by (name) (rate(podman_container_cpu_seconds_total{name=~"(mystock|myeye).*"}[5m])) '
                            'or sum by (name) (rate(container_cpu_usage_seconds_total{name=~"(mystock|myeye).*"}[5m]))',
             legend="{{name}}"), 12, 9)
    b.add(ts("Memory", 'sum by (name) (podman_container_mem_usage_bytes{name=~"(mystock|myeye).*"}) '
                       'or sum by (name) (container_memory_working_set_bytes{name=~"(mystock|myeye).*"})',
             "bytes", legend="{{name}}"), 12, 9)
    b.add(ts("Network in", 'sum by (name) (rate(podman_container_net_input_total{name=~"(mystock|myeye).*"}[5m])) '
                           'or sum by (name) (rate(container_network_receive_bytes_total{name=~"(mystock|myeye).*"}[5m]))',
             "Bps", legend="{{name}}"), 12, 8)
    b.add(ts("Network out", 'sum by (name) (rate(podman_container_net_output_total{name=~"(mystock|myeye).*"}[5m])) '
                            'or sum by (name) (rate(container_network_transmit_bytes_total{name=~"(mystock|myeye).*"}[5m]))',
             "Bps", legend="{{name}}"), 12, 8)
    b.add(table("Container state", [('podman_container_state{name=~"(mystock|myeye).*"}', "state"),
                                     ('changes(podman_container_started_seconds{name=~"(mystock|myeye).*"}[24h])',
                                      "starts 24h")]), 24, 8)
    b.row("Kubernetes")
    ns = 'namespace=~"$namespace"'
    b.add(stat("Pods not ready", f'sum(kube_pod_status_ready{{{ns}, condition="false"}}) or vector(0)',
               thresholds=[("green", None), ("red", 1)]), 6, 4)
    b.add(stat("Restarts (1h)", f'sum(increase(kube_pod_container_status_restarts_total{{{ns}}}[1h])) or vector(0)',
               thresholds=[("green", None), ("orange", 1), ("red", 5)]), 6, 4)
    b.add(stat("Deployments degraded", f'count(kube_deployment_spec_replicas{{{ns}}} != '
                                       f'kube_deployment_status_replicas_available{{{ns}}}) or vector(0)',
               thresholds=[("green", None), ("red", 1)]), 6, 4)
    b.add(stat("Nodes not ready", 'count(kube_node_status_condition{condition="Ready",status="true"} == 0) '
                                  'or vector(0)', thresholds=[("green", None), ("red", 1)]), 6, 4)
    b.add(ts("Pod CPU (cores)", f'sum by (pod) (rate(container_cpu_usage_seconds_total{{{ns}, container!=""}}[5m]))',
             legend="{{pod}}"), 12, 9)
    b.add(ts("Pod memory (working set)", f'sum by (pod) (container_memory_working_set_bytes{{{ns}, container!=""}})',
             "bytes", legend="{{pod}}"), 12, 9)
    b.add(ts("CPU % of limit", f'100 * sum by (pod, container) (rate(container_cpu_usage_seconds_total{{{ns}, '
                               f'container!=""}}[5m])) / sum by (pod, container) (kube_pod_container_resource_limits'
                               f'{{{ns}, resource="cpu"}})', "percent", legend="{{pod}}/{{container}}"), 12, 8)
    b.add(ts("Memory % of limit", f'100 * sum by (pod, container) (container_memory_working_set_bytes{{{ns}, '
                                  f'container!=""}}) / sum by (pod, container) (kube_pod_container_resource_limits'
                                  f'{{{ns}, resource="memory"}})', "percent", legend="{{pod}}/{{container}}"), 12, 8)
    b.add(ts("Pod network in", f'sum by (pod) (rate(container_network_receive_bytes_total{{{ns}}}[5m]))', "Bps",
             legend="{{pod}}"), 12, 8)
    b.add(ts("Pod network out", f'sum by (pod) (rate(container_network_transmit_bytes_total{{{ns}}}[5m]))', "Bps",
             legend="{{pod}}"), 12, 8)
    b.add(table("Deployments", [(f'kube_deployment_spec_replicas{{{ns}}}', "desired"),
                                (f'kube_deployment_status_replicas_available{{{ns}}}', "available"),
                                (f'kube_deployment_status_replicas_updated{{{ns}}}', "updated")]), 12, 9)
    b.add(table("Pods with restarts / waiting reasons", [
        (f'sum by (namespace, pod) (kube_pod_container_status_restarts_total{{{ns}}}) > 0', "restarts"),
        (f'sum by (namespace, pod, reason) (kube_pod_container_status_waiting_reason{{{ns}}}) > 0', "waiting")]),
        12, 9)
    b.add(ts("Node CPU %", '100 * (1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m])))',
             "percent", legend="{{instance}}"), 8, 8)
    b.add(ts("Node memory %", '100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)', "percent",
             legend="{{instance}}"), 8, 8)
    b.add(ts("PVC used %", f'100 * kubelet_volume_stats_used_bytes{{{ns}}} / kubelet_volume_stats_capacity_bytes'
                           f'{{{ns}}}', "percent", legend="{{persistentvolumeclaim}}"), 8, 8)
    return b


def postgres() -> Board:
    b = Board("myeye-postgres", "myEye · PostgreSQL",
              "Availability, connections, transactions, query performance, replication and storage.", ["database"],
              [var_query("datname", "Database", 'label_values(pg_stat_database_numbackends, datname)')])
    db = 'datname=~"$datname"'
    b.add(stat("PostgreSQL", 'pg_up', mappings=UP_MAP, thresholds=[("red", None), ("green", 1)]), 4, 4)
    b.add(stat("Connections used", '100 * sum(pg_stat_activity_count) / max(pg_settings_max_connections)', "percent",
               thresholds=[("green", None), ("orange", 70), ("red", 85)]), 5, 4)
    b.add(stat("Longest transaction", '(time() - (pg_long_running_transactions_oldest_timestamp_seconds > 0)) or vector(0)',
               "s", thresholds=[("green", None), ("orange", 60), ("red", 300)]), 5, 4)
    b.add(stat("Replication lag", 'max(pg_replication_lag_seconds) or vector(0)', "s",
               thresholds=[("green", None), ("orange", 10), ("red", 30)]), 5, 4)
    b.add(stat("Uptime", 'time() - pg_postmaster_start_time_seconds', "s", color_mode="none"), 5, 4)
    b.add(ts("Connections by state", 'sum by (state) (pg_stat_activity_count)', legend="{{state}}", stack=True), 12, 8)
    b.add(ts("Backends per database", f'pg_stat_database_numbackends{{{db}}}', legend="{{datname}}"), 12, 8)
    b.add(ts("Transactions / s", [(f'sum by (datname) (rate(pg_stat_database_xact_commit{{{db}}}[5m]))',
                                   "{{datname}} commit"),
                                  (f'sum by (datname) (rate(pg_stat_database_xact_rollback{{{db}}}[5m]))',
                                   "{{datname}} rollback")], "ops"), 12, 8)
    b.add(ts("Rows / s", [(f'sum(rate(pg_stat_database_tup_fetched{{{db}}}[5m]))', "fetched"),
                          (f'sum(rate(pg_stat_database_tup_inserted{{{db}}}[5m]))', "inserted"),
                          (f'sum(rate(pg_stat_database_tup_updated{{{db}}}[5m]))', "updated"),
                          (f'sum(rate(pg_stat_database_tup_deleted{{{db}}}[5m]))', "deleted")], "ops"), 12, 8)
    b.add(ts("Cache hit ratio", f'100 * sum by (datname) (rate(pg_stat_database_blks_hit{{{db}}}[5m])) / '
                                f'(sum by (datname) (rate(pg_stat_database_blks_hit{{{db}}}[5m])) + sum by (datname) '
                                f'(rate(pg_stat_database_blks_read{{{db}}}[5m])))', "percent",
             legend="{{datname}}"), 12, 8)
    b.add(ts("Deadlocks & conflicts", [(f'sum by (datname) (increase(pg_stat_database_deadlocks{{{db}}}[5m]))',
                                        "{{datname}} deadlocks"),
                                       (f'sum by (datname) (increase(pg_stat_database_conflicts{{{db}}}[5m]))',
                                        "{{datname}} conflicts")]), 12, 8)
    b.add(ts("Database size", f'pg_database_size_bytes{{{db}}}', "bytes", legend="{{datname}}"), 12, 8)
    b.add(ts("Temp files written", f'sum by (datname) (rate(pg_stat_database_temp_bytes{{{db}}}[5m]))', "Bps",
             legend="{{datname}}"), 12, 8)
    b.add(ts("Locks by mode", 'sum by (mode) (pg_locks_count)', legend="{{mode}}"), 12, 8)
    b.add(ts("Checkpoints & WAL", [('rate(pg_stat_bgwriter_checkpoints_timed_total[5m])', "timed checkpoints"),
                                   ('rate(pg_stat_bgwriter_checkpoints_req_total[5m])', "requested checkpoints")]),
          12, 8)
    return b


def redis() -> Board:
    b = Board("myeye-redis", "myEye · Redis",
              "Availability, memory, clients, cache hit ratio, evictions, replication and command throughput.",
              ["cache"])
    b.add(stat("Redis", 'redis_up', mappings=UP_MAP, thresholds=[("red", None), ("green", 1)]), 4, 4)
    b.add(stat("Hit ratio (10m)", '100 * rate(redis_keyspace_hits_total[10m]) / (rate(redis_keyspace_hits_total[10m])'
                                  ' + rate(redis_keyspace_misses_total[10m]))', "percent",
               thresholds=[("red", None), ("orange", 80), ("green", 90)]), 5, 4)
    b.add(stat("Clients", 'redis_connected_clients', color_mode="none"), 5, 4)
    b.add(stat("Replicas", 'redis_connected_slaves', color_mode="none"), 5, 4)
    b.add(stat("Uptime", 'redis_uptime_in_seconds', "s", color_mode="none"), 5, 4)
    b.add(ts("Memory", [('redis_memory_used_bytes', "used"), ('redis_memory_max_bytes', "maxmemory"),
                        ('redis_memory_used_rss_bytes', "rss")], "bytes"), 12, 8)
    b.add(ts("Commands / s", 'sum by (cmd) (rate(redis_commands_total[5m]))', "ops", legend="{{cmd}}"), 12, 8)
    b.add(ts("Hits / misses", [('rate(redis_keyspace_hits_total[5m])', "hits"),
                               ('rate(redis_keyspace_misses_total[5m])', "misses")], "ops"), 12, 8)
    b.add(ts("Evicted & expired keys", [('rate(redis_evicted_keys_total[5m])', "evicted"),
                                        ('rate(redis_expired_keys_total[5m])', "expired")], "ops"), 12, 8)
    b.add(ts("Keys per db", 'redis_db_keys', legend="{{db}}"), 12, 8)
    b.add(ts("Clients", [('redis_connected_clients', "connected"), ('redis_blocked_clients', "blocked"),
                         ('rate(redis_rejected_connections_total[5m])', "rejected/s")]), 12, 8)
    b.add(ts("Network", [('rate(redis_net_input_bytes_total[5m])', "in"),
                         ('rate(redis_net_output_bytes_total[5m])', "out")], "Bps"), 12, 8)
    b.add(ts("Command latency (avg)", 'rate(redis_commands_duration_seconds_total[5m]) / '
                                      'rate(redis_commands_total[5m])', "s", legend="{{cmd}}"), 12, 8)
    return b


def elasticsearch() -> Board:
    b = Board("myeye-elasticsearch", "myEye · Elasticsearch",
              "Cluster health, nodes, shard allocation, indexing and search performance, disk and JVM memory.",
              ["search"])
    b.add(stat("Cluster status", 'max(elasticsearch_cluster_health_status{color="green"}) * 2 + '
                                 'max(elasticsearch_cluster_health_status{color="yellow"})',
               mappings=[{"type": "value", "options": {"2": {"text": "GREEN", "color": "green"},
                                                        "1": {"text": "YELLOW", "color": "orange"},
                                                        "0": {"text": "RED", "color": "red"}}}],
               thresholds=[("red", None), ("orange", 1), ("green", 2)]), 4, 4)
    b.add(stat("Nodes", 'elasticsearch_cluster_health_number_of_nodes', color_mode="none"), 4, 4)
    b.add(stat("Active shards", 'elasticsearch_cluster_health_active_shards', color_mode="none"), 4, 4)
    b.add(stat("Unassigned shards", 'elasticsearch_cluster_health_unassigned_shards',
               thresholds=[("green", None), ("orange", 1)]), 4, 4)
    b.add(stat("Relocating / initializing", 'elasticsearch_cluster_health_relocating_shards + '
                                            'elasticsearch_cluster_health_initializing_shards', color_mode="none"), 4, 4)
    b.add(stat("Pending tasks", 'elasticsearch_cluster_health_number_of_pending_tasks',
               thresholds=[("green", None), ("orange", 5)]), 4, 4)
    b.add(ts("Indexing rate", 'sum by (name) (rate(elasticsearch_indices_indexing_index_total[5m]))', "ops",
             legend="{{name}}"), 12, 8)
    b.add(ts("Search rate", 'sum by (name) (rate(elasticsearch_indices_search_query_total[5m]))', "ops",
             legend="{{name}}"), 12, 8)
    b.add(ts("Search latency (avg)", '1000 * rate(elasticsearch_indices_search_query_time_seconds[5m]) / '
                                     'rate(elasticsearch_indices_search_query_total[5m])', "ms",
             legend="{{name}}"), 12, 8)
    b.add(ts("Indexing latency (avg)", '1000 * rate(elasticsearch_indices_indexing_index_time_seconds_total[5m]) / '
                                       'rate(elasticsearch_indices_indexing_index_total[5m])', "ms",
             legend="{{name}}"), 12, 8)
    b.add(ts("JVM heap %", '100 * elasticsearch_jvm_memory_used_bytes{area="heap"} / '
                           'elasticsearch_jvm_memory_max_bytes{area="heap"}', "percent", legend="{{name}}"), 12, 8)
    b.add(ts("GC time", 'rate(elasticsearch_jvm_gc_collection_seconds_sum[5m])', "s", legend="{{name}} {{gc}}"),
          12, 8)
    b.add(ts("Disk used %", '100 * (1 - elasticsearch_filesystem_data_available_bytes / '
                            'elasticsearch_filesystem_data_size_bytes)', "percent", legend="{{name}}"), 12, 8)
    b.add(ts("Thread pool rejections", 'rate(elasticsearch_thread_pool_rejected_count[5m]) > 0', "ops",
             legend="{{name}} {{type}}"), 12, 8)
    b.add(ts("Shards", [('elasticsearch_cluster_health_active_primary_shards', "primary"),
                        ('elasticsearch_cluster_health_active_shards', "active"),
                        ('elasticsearch_cluster_health_unassigned_shards', "unassigned")]), 12, 8)
    b.add(ts("Documents", 'sum by (name) (elasticsearch_indices_docs)', legend="{{name}}"), 12, 8)
    return b


def application() -> Board:
    b = Board("myeye-application", "myEye · Application & APIs",
              "API availability, throughput, error rates and latency per myStock service, with health checks.",
              ["application"], [var_query("service", "Service", 'label_values(http_requests_total, service)')])
    sv = 'service=~"$service"'
    b.add(stat("Service metrics", f'up{{job="mystock-services", {sv}}}', mappings=UP_MAP, legend="{{service}}",
               thresholds=[("red", None), ("green", 1)]), 24, 5)
    b.add(ts("Requests / s", f'service:http_requests:rate5m{{{sv}}}', "reqps", legend="{{service}}"), 8, 8)
    b.add(ts("5xx %", f'service:http_error_ratio:percent5m{{{sv}}}', "percent", legend="{{service}}",
             thresholds=[("green", None), ("red", 5)]), 8, 8)
    b.add(ts("4xx / s", f'sum by (service) (rate(http_requests_total{{{sv}, status=~"4.."}}[5m]))', "reqps",
             legend="{{service}}"), 8, 8)
    b.add(ts("p95 latency", f'service:http_latency:p95_5m{{{sv}}}', "s", legend="{{service}}"), 12, 8)
    b.add(ts("p99 latency", f'service:http_latency:p99_5m{{{sv}}}', "s", legend="{{service}}"), 12, 8)
    b.add(table("Slowest routes (p95, 1h)",
                f'topk(15, histogram_quantile(0.95, sum by (service, route, le) '
                f'(rate(http_request_duration_seconds_bucket{{{sv}, route!~"/health.*|/metrics"}}[1h]))))',
                overrides=[{"matcher": {"id": "byName", "options": "Value"},
                            "properties": [{"id": "unit", "value": "s"}]}]), 12, 9)
    b.add(table("Routes with server errors (1h)",
                f'topk(15, sum by (service, route, status) (increase(http_requests_total{{{sv}, status=~"5.."}}'
                f'[1h])) > 0)'), 12, 9)
    b.add(ts("Health-check latency", 'myeye_probe_latency_seconds', "s", legend="{{component}}"), 12, 8)
    b.add(ts("Black-box probe", [('probe_success', "{{instance}} up"),
                                 ('probe_duration_seconds', "{{instance}} seconds")]), 12, 8)
    b.add(ts("Process memory", 'process_resident_memory_bytes{job="mystock-services"}', "bytes",
             legend="{{service}}"), 12, 8)
    b.add(ts("Process CPU", 'rate(process_cpu_seconds_total{job="mystock-services"}[5m])', legend="{{service}}"),
          12, 8)
    return b


def logs_board() -> Board:
    b = Board("myeye-logs", "myEye · Logs",
              "Centralised logs of every container: volume by service and level, errors, free-text search.",
              ["logs"], [
                  var_query("service", "Service", 'label_values(service)', ds=LOKI),
                  var_query("level", "Level", 'label_values(level)', ds=LOKI),
                  {"name": "search", "label": "Contains", "type": "textbox", "query": "", "current": {}}])
    sel = '{service=~"$service", level=~"$level"}'
    b.add(ts("Log lines by service", f'sum by (service) (count_over_time({sel} |= "$search" [$__auto]))',
             legend="{{service}}", ds=LOKI, stack=True), 12, 8)
    b.add(ts("Errors by service", [(f'sum by (service) (count_over_time({{service=~"$service", '
                                    f'level=~"ERROR|CRITICAL"}} |= "$search" [$__auto]))', "{{service}}")],
             ds=LOKI, stack=True), 12, 8)
    b.add(logs("Logs", f'{sel} |= "$search"'), 24, 20)
    return b


BOARDS = [overview, containers, postgres, redis, elasticsearch, application, logs_board]


def render() -> dict[str, str]:
    return {f"{fn().uid}.json": json.dumps(fn().json(), indent=2, sort_keys=False) + "\n" for fn in BOARDS}


def main() -> int:
    files = render()
    if "--check" in sys.argv:
        stale = [n for n, body in files.items() if not (OUT / n).exists() or (OUT / n).read_text() != body]
        for n in stale:
            print(f"out of date: {OUT / n}")
        return 1 if stale else 0
    OUT.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        (OUT / name).write_text(body)
        print(f"wrote {OUT / name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
