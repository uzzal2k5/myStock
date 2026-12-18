"""Service-level health checks: HTTP, TCP, PostgreSQL, Redis, Elasticsearch and PromQL probes."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse

import asyncpg
import httpx
from redis.asyncio import Redis

from app.models.components import Component


@dataclass(frozen=True)
class ProbeResult:
    status: str  # up | degraded | down
    latency_ms: float | None
    detail: str

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "latency_ms": self.latency_ms, "detail": self.detail}


class InstantQuery(Protocol):
    async def instant(self, query: str) -> list[dict[str, Any]]: ...


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


def _graded(component: Component, latency: float, detail: str) -> ProbeResult:
    warn = component.probe.latency_warn_ms
    if warn is not None and latency > warn:
        return ProbeResult("degraded", latency, f"{detail}; slow ({latency:.0f} ms > {warn:.0f} ms)")
    return ProbeResult("up", latency, detail)


async def _http(c: Component, client: httpx.AsyncClient, timeout: float) -> ProbeResult:
    start = time.perf_counter()
    resp = await client.get(c.probe.target, timeout=timeout)
    latency = _ms(start)
    lo, hi = c.probe.expect_status
    if lo <= resp.status_code <= hi:
        return _graded(c, latency, f"HTTP {resp.status_code}")
    return ProbeResult("down", latency, f"HTTP {resp.status_code}")


async def _tcp(c: Component, timeout: float) -> ProbeResult:
    host, _, port = c.probe.target.rpartition(":")
    start = time.perf_counter()
    _, writer = await asyncio.wait_for(asyncio.open_connection(host.strip("[]"), int(port)), timeout)
    latency = _ms(start)
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:  # pragma: no cover - peer reset on close
        pass
    return _graded(c, latency, "TCP connect ok")


async def _postgres(c: Component, timeout: float) -> ProbeResult:
    start = time.perf_counter()
    conn = await asyncpg.connect(c.probe.target.replace("postgresql+asyncpg://", "postgresql://", 1),
                                 timeout=timeout)
    try:
        in_recovery = await conn.fetchval("SELECT pg_is_in_recovery()", timeout=timeout)
    finally:
        await conn.close()
    return _graded(c, _ms(start), "replica (read-only)" if in_recovery else "primary accepting queries")


async def _redis(c: Component, timeout: float) -> ProbeResult:
    start = time.perf_counter()
    client = Redis.from_url(c.probe.target, socket_timeout=timeout, socket_connect_timeout=timeout)
    try:
        await client.ping()
        role = (await client.info("replication")).get("role", "master")
    finally:
        await client.aclose()
    return _graded(c, _ms(start), f"PING ok, role {role}")


async def _elasticsearch(c: Component, client: httpx.AsyncClient, timeout: float) -> ProbeResult:
    start = time.perf_counter()
    resp = await client.get(c.probe.target.rstrip("/") + "/_cluster/health", timeout=timeout)
    latency = _ms(start)
    if resp.status_code != 200:
        return ProbeResult("down", latency, f"HTTP {resp.status_code}")
    body = resp.json()
    health = body.get("status", "red")
    detail = (f"cluster {health}, {body.get('number_of_nodes', '?')} nodes, "
              f"{body.get('unassigned_shards', 0)} unassigned shards")
    if health == "red":
        return ProbeResult("down", latency, detail)
    if health == "yellow":
        return ProbeResult("degraded", latency, detail)
    return _graded(c, latency, detail)


async def _promql(c: Component, prometheus: InstantQuery | None) -> ProbeResult:
    if prometheus is None:
        return ProbeResult("down", None, "Prometheus is not configured")
    start = time.perf_counter()
    result = await prometheus.instant(c.probe.target)
    latency = _ms(start)
    if not result:
        return ProbeResult("down", latency, "query returned no data")
    value = float(result[0]["value"][1])
    if value > 0:
        return ProbeResult("up", latency, f"value {value:g}")
    return ProbeResult("down", latency, f"value {value:g}")


def _redact(text: str) -> str:
    """Error strings can echo a DSN: never return credentials."""
    for token in text.split():
        parsed = urlparse(token.strip("'\"(),"))
        if parsed.password:
            text = text.replace(parsed.password, "***")
    return text[:500]


async def run_probe(c: Component, *, http: httpx.AsyncClient, prometheus: InstantQuery | None,
                    default_timeout: float) -> ProbeResult | None:
    """Returns None for components without a probe (their status comes from alerts only)."""
    timeout = c.probe.timeout_seconds or default_timeout
    kind = c.probe.type
    if kind == "none":
        return None
    if not c.probe.target:
        return ProbeResult("down", None, "probe target is empty (environment variable not set?)")
    start = time.perf_counter()
    try:
        match kind:
            case "http":
                coro = _http(c, http, timeout)
            case "tcp":
                coro = _tcp(c, timeout)
            case "postgres":
                coro = _postgres(c, timeout)
            case "redis":
                coro = _redis(c, timeout)
            case "elasticsearch":
                coro = _elasticsearch(c, http, timeout)
            case _:
                coro = _promql(c, prometheus)
        return await asyncio.wait_for(coro, timeout + 1)
    except (TimeoutError, asyncio.TimeoutError):
        return ProbeResult("down", _ms(start), f"timed out after {timeout:g}s")
    except Exception as exc:  # noqa: BLE001 - every failure is a "down" result, never a crash
        return ProbeResult("down", _ms(start), _redact(f"{type(exc).__name__}: {exc}"))
