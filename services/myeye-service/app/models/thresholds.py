"""Alert thresholds an admin can change from myEye without editing Prometheus rules.

myEye exports each value as ``myeye_threshold{key="..."}``. The Prometheus recording rules in
infrastructure/myeye/prometheus/rules/thresholds.rules.yml turn them into
``myeye:threshold{key="..."}``, falling back to the same defaults as below when myEye is unreachable,
and every alert rule compares against that series.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ThresholdSpec:
    key: str
    default: float
    unit: str
    minimum: float
    maximum: float
    description: str


THRESHOLDS: tuple[ThresholdSpec, ...] = (
    ThresholdSpec("host_cpu_percent", 85, "%", 1, 100, "Node / host CPU busy"),
    ThresholdSpec("host_memory_percent", 90, "%", 1, 100, "Node / host memory used"),
    ThresholdSpec("host_disk_percent", 85, "%", 1, 100, "Filesystem used on any node / host disk"),
    ThresholdSpec("container_cpu_percent", 90, "%", 1, 100, "Container CPU as a share of its limit"),
    ThresholdSpec("container_memory_percent", 90, "%", 1, 100, "Container memory as a share of its limit"),
    ThresholdSpec("container_restarts", 3, "restarts / 15m", 1, 100, "Container or pod restarts in 15 minutes"),
    ThresholdSpec("api_error_rate_percent", 5, "%", 0.1, 100, "Share of HTTP 5xx responses per service"),
    ThresholdSpec("api_p95_latency_seconds", 1.0, "s", 0.05, 60, "95th percentile API response time"),
    ThresholdSpec("probe_latency_seconds", 2.0, "s", 0.05, 60, "Health-check response time"),
    ThresholdSpec("pg_connections_percent", 80, "%", 1, 100, "PostgreSQL connections used of max_connections"),
    ThresholdSpec("pg_replication_lag_seconds", 30, "s", 1, 86400, "PostgreSQL replica lag"),
    ThresholdSpec("pg_long_query_seconds", 300, "s", 5, 86400, "Longest running PostgreSQL query"),
    ThresholdSpec("pg_deadlocks", 1, "deadlocks / 10m", 1, 1000, "PostgreSQL deadlocks in 10 minutes"),
    ThresholdSpec("redis_memory_percent", 85, "%", 1, 100, "Redis memory used of maxmemory (or host memory)"),
    ThresholdSpec("redis_hit_ratio_percent", 80, "%", 1, 100, "Redis cache hit ratio lower bound"),
    ThresholdSpec("redis_evictions", 100, "keys / 5m", 1, 1_000_000, "Redis evicted keys in 5 minutes"),
    ThresholdSpec("es_disk_percent", 85, "%", 1, 100, "Elasticsearch node disk used"),
    ThresholdSpec("es_jvm_heap_percent", 85, "%", 1, 100, "Elasticsearch JVM heap used"),
    ThresholdSpec("es_search_latency_ms", 500, "ms", 1, 60000, "Elasticsearch average search latency"),
)

SPECS = {t.key: t for t in THRESHOLDS}
