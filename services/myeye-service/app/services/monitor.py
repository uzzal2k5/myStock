"""Probe scheduler: checks every component, keeps state, records downtime and opens/resolves incidents.

Several myEye replicas can run (high availability). Only the replica holding a PostgreSQL advisory lock
runs the probe cycle; the others take over within one interval if it dies. Every replica refreshes its
Prometheus gauges from the shared database so any replica can be scraped.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg
import httpx
from prometheus_client import CollectorRegistry, Gauge
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.models.components import Component, Registry
from app.models.db.tables import (
    component_checks,
    component_state,
    downtimes,
    incidents,
    maintenance_windows,
    thresholds,
)
from app.models.thresholds import THRESHOLDS
from app.services.incidents import _event, open_incident, resolve_fingerprint
from app.services.notifications import Notifier
from app.services.probes.checkers import InstantQuery, ProbeResult, run_probe

log = logging.getLogger("myeye.monitor")
LOCK_KEY = 0x6D79457965  # "myEye"
STATUS_VALUE = {"up": 1.0, "degraded": 0.5, "down": 0.0, "unknown": -1.0}


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MonitorMetrics:
    def __init__(self, registry: CollectorRegistry):
        self.status = Gauge("myeye_component_status", "1 up, 0.5 degraded, 0 down, -1 unknown",
                            ["component", "kind", "group", "critical"], registry=registry)
        self.up = Gauge("myeye_component_up", "1 when the component's health check passes",
                        ["component", "kind"], registry=registry)
        self.latency = Gauge("myeye_probe_latency_seconds", "Latest health-check latency",
                             ["component"], registry=registry)
        self.threshold = Gauge("myeye_threshold", "Alert threshold configured in myEye", ["key"], registry=registry)
        self.open_incidents = Gauge("myeye_open_incidents", "Unresolved incidents", ["severity"], registry=registry)
        self.leader = Gauge("myeye_monitor_leader", "1 on the replica running the probe cycle", registry=registry)
        self.cycle_seconds = Gauge("myeye_probe_cycle_seconds", "Duration of the last probe cycle",
                                   registry=registry)


async def in_maintenance(conn: AsyncConnection, component: str, at: datetime) -> bool:
    row = (await conn.execute(select(maintenance_windows.c.id).where(
        maintenance_windows.c.starts_at <= at, maintenance_windows.c.ends_at > at,
        or_(maintenance_windows.c.component.is_(None), maintenance_windows.c.component == component)).limit(1))
    ).first()
    return row is not None


class Monitor:
    def __init__(self, engine: AsyncEngine, database_url: str, registry: Registry, http: httpx.AsyncClient,
                 prometheus: InstantQuery | None, notifier: Notifier, metrics: MonitorMetrics, *,
                 interval: float, timeout: float, retention_days: int, failure_threshold: int = 2):
        self.engine = engine
        self.dsn = database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
        self.registry = registry
        self.http = http
        self.prometheus = prometheus
        self.notifier = notifier
        self.metrics = metrics
        self.interval = interval
        self.timeout = timeout
        self.retention = timedelta(days=retention_days)
        self.failure_threshold = failure_threshold
        self._lock_conn: asyncpg.Connection | None = None
        self._last_purge = datetime.min.replace(tzinfo=timezone.utc)
        self._stop = asyncio.Event()

    # ---- leader election ----------------------------------------------------------------------
    async def _is_leader(self) -> bool:
        try:
            if self._lock_conn is not None and not self._lock_conn.is_closed():
                await self._lock_conn.fetchval("SELECT 1")
                return True
            conn = await asyncpg.connect(self.dsn, timeout=self.timeout)
            if await conn.fetchval("SELECT pg_try_advisory_lock($1)", LOCK_KEY):
                self._lock_conn = conn
                log.info("monitor_leader_acquired")
                return True
            await conn.close()
        except (OSError, asyncpg.PostgresError, asyncio.TimeoutError) as exc:
            log.warning("monitor_leader_check_failed", extra={"error": type(exc).__name__})
            await self._release()
        return False

    async def _release(self) -> None:
        if self._lock_conn is not None:
            try:
                await self._lock_conn.close()
            except Exception:  # noqa: BLE001  # pragma: no cover
                pass
            self._lock_conn = None

    # ---- loop ---------------------------------------------------------------------------------
    async def run_forever(self) -> None:
        while not self._stop.is_set():
            started = asyncio.get_running_loop().time()
            try:
                leader = await self._is_leader()
                self.metrics.leader.set(1 if leader else 0)
                if leader:
                    await self.cycle()
                await self.refresh_gauges()
            except Exception:  # noqa: BLE001 - the loop must survive any single failure
                log.exception("monitor_cycle_failed")
            elapsed = asyncio.get_running_loop().time() - started
            try:
                await asyncio.wait_for(self._stop.wait(), max(1.0, self.interval - elapsed))
            except asyncio.TimeoutError:
                pass
        await self._release()

    async def stop(self) -> None:
        self._stop.set()

    async def cycle(self) -> None:
        start = asyncio.get_running_loop().time()
        sem = asyncio.Semaphore(16)

        async def one(c: Component) -> None:
            async with sem:
                result = await run_probe(c, http=self.http, prometheus=self.prometheus,
                                         default_timeout=self.timeout)
            if result is not None:
                await self.record(c, result, source="monitor")

        await asyncio.gather(*(one(c) for c in self.registry.components))
        self.metrics.cycle_seconds.set(asyncio.get_running_loop().time() - start)
        if _now() - self._last_purge > timedelta(hours=6):
            await self.purge()

    async def purge(self) -> int:
        async with self.engine.begin() as conn:
            res = await conn.execute(delete(component_checks).where(
                component_checks.c.checked_at < _now() - self.retention))
        self._last_purge = _now()
        return res.rowcount or 0

    async def check_now(self, c: Component) -> ProbeResult | None:
        """On-demand service-level health check (operator action); recorded like a scheduled one."""
        result = await run_probe(c, http=self.http, prometheus=self.prometheus, default_timeout=self.timeout)
        if result is not None:
            await self.record(c, result, source="manual")
        return result

    # ---- state machine ------------------------------------------------------------------------
    async def record(self, c: Component, result: ProbeResult, *, source: str) -> str:
        now = _now()
        events: list[dict[str, Any]] = []
        async with self.engine.begin() as conn:
            await conn.execute(component_checks.insert().values(
                component=c.name, checked_at=now, status=result.status, latency_ms=result.latency_ms,
                detail=result.detail, source=source))
            state = (await conn.execute(select(component_state).where(component_state.c.component == c.name)
                                        .with_for_update())).mappings().first()
            prev = state["status"] if state else "unknown"
            fails = (state["consecutive_failures"] if state else 0)
            oks = (state["consecutive_successes"] if state else 0)
            if result.status == "down":
                fails, oks = fails + 1, 0
                new = "down" if fails >= self.failure_threshold else prev
            else:
                fails, oks = 0, oks + 1
                new = result.status
            since = state["since"] if state and new == prev else now
            values = dict(status=new, since=since, last_checked_at=now, last_latency_ms=result.latency_ms,
                          last_detail=result.detail, consecutive_failures=fails, consecutive_successes=oks)
            stmt = pg_insert(component_state).values(component=c.name, **values)
            await conn.execute(stmt.on_conflict_do_update(index_elements=[component_state.c.component], set_=values))
            if new == "down" and prev != "down":
                events += await self._went_down(conn, c, result, now)
            elif prev == "down" and new != "down":
                events += await self._recovered(conn, c, now)
        for ev in events:
            self.notifier.notify_later(ev)
        return new

    async def _went_down(self, conn: AsyncConnection, c: Component, result: ProbeResult,
                         now: datetime) -> list[dict[str, Any]]:
        incident_id = None
        events: list[dict[str, Any]] = []
        if not await in_maintenance(conn, c.name, now):
            row, created = await open_incident(
                conn, fingerprint=f"probe:{c.name}", title=f"{c.display_name} is down",
                severity="critical" if c.critical else "warning", source="probe", component=c.name,
                summary=f"Health check failed {self.failure_threshold}x: {result.detail}",
                labels={"component": c.name, "kind": c.kind}, actor="monitor")
            incident_id = row["id"]
            if created:
                events.append(_event(row, "incident.opened"))
        await conn.execute(pg_insert(downtimes).values(
            id=uuid.uuid4(), component=c.name, started_at=now, reason=result.detail, incident_id=incident_id
        ).on_conflict_do_nothing())
        log.warning("component_down", extra={"component": c.name, "detail": result.detail})
        return events

    async def _recovered(self, conn: AsyncConnection, c: Component, now: datetime) -> list[dict[str, Any]]:
        await conn.execute(update(downtimes).where(downtimes.c.component == c.name, downtimes.c.ended_at.is_(None))
                           .values(ended_at=now))
        row = await resolve_fingerprint(conn, f"probe:{c.name}", "monitor", "Health check passing again")
        log.info("component_recovered", extra={"component": c.name})
        return [_event(row, "incident.resolved")] if row else []

    # ---- gauges -------------------------------------------------------------------------------
    async def refresh_gauges(self) -> None:
        async with self.engine.connect() as conn:
            states = {r["component"]: r for r in (await conn.execute(select(component_state))).mappings().all()}
            values = {r["key"]: r["value"] for r in (await conn.execute(select(thresholds))).mappings().all()}
            open_counts = dict((await conn.execute(select(incidents.c.severity, func.count()).where(
                incidents.c.status != "resolved").group_by(incidents.c.severity))).all())
        for c in self.registry.components:
            st = states.get(c.name)
            status = st["status"] if st else "unknown"
            self.metrics.status.labels(c.name, c.kind, c.group, str(c.critical).lower()).set(STATUS_VALUE[status])
            if c.probe.type != "none":
                self.metrics.up.labels(c.name, c.kind).set(1 if status in ("up", "degraded") else 0)
            if st and st["last_latency_ms"] is not None:
                self.metrics.latency.labels(c.name).set(st["last_latency_ms"] / 1000)
        for spec in THRESHOLDS:
            self.metrics.threshold.labels(spec.key).set(values.get(spec.key, spec.default))
        for sev in ("critical", "warning", "info"):
            self.metrics.open_incidents.labels(sev).set(open_counts.get(sev, 0))
