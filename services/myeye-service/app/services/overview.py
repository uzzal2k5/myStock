"""Unified status: health, dependency impact, uptime, resource usage, incidents and firing alerts."""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from common_errors import AppError, BadRequestError, NotFoundError
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models.components import RESOURCE_METRICS, Component, Registry
from app.models.db.tables import component_checks, component_state, incidents
from app.services.clients.observability import AlertmanagerClient, PrometheusClient

log = logging.getLogger("myeye.overview")
RANGES = {"1h": (timedelta(hours=1), 30), "6h": (timedelta(hours=6), 120), "24h": (timedelta(hours=24), 300),
          "7d": (timedelta(days=7), 1800), "30d": (timedelta(days=30), 7200)}


def _effective(status: str, deps_down: list[str]) -> str:
    if status in ("up", "degraded") and deps_down:
        return "impacted"
    return status


class OverviewService:
    def __init__(self, engine: AsyncEngine, registry: Registry, prometheus: PrometheusClient,
                 alertmanager: AlertmanagerClient):
        self.engine = engine
        self.registry = registry
        self.prometheus = prometheus
        self.alertmanager = alertmanager
        self._resource_cache: tuple[float, dict[str, dict[str, float]]] = (0.0, {})

    async def _uptime(self, since: datetime) -> dict[str, float]:
        ok = func.sum(case((component_checks.c.status.in_(("up", "degraded")), 1), else_=0))
        async with self.engine.connect() as conn:
            rows = (await conn.execute(select(component_checks.c.component, ok, func.count()).where(
                component_checks.c.checked_at >= since).group_by(component_checks.c.component))).all()
        return {name: round(100 * float(good) / total, 3) for name, good, total in rows if total}

    async def resources(self) -> dict[str, dict[str, float]]:
        """Latest CPU / memory / network / restarts per component (cached 15 s, best effort)."""
        cached_at, cached = self._resource_cache
        if time.monotonic() - cached_at < 15:
            return cached
        out: dict[str, dict[str, float]] = {}
        targets = [c for c in self.registry.components if c.metrics_target]
        if self.prometheus.configured and targets and self.registry.resource_queries:
            union = "|".join(f"(?:{c.metrics_target})" for c in targets)
            patterns = [(c.name, re.compile(c.metrics_target)) for c in targets]
            for metric, template in self.registry.resource_queries.items():
                try:
                    series = await self.prometheus.instant(template.replace("{targets}", union))
                except AppError as exc:
                    log.warning("resource_query_failed", extra={"metric": metric, "error": exc.detail})
                    continue
                for s in series:
                    value = s["metric"].get(self.registry.match_label, "")
                    for name, rx in patterns:
                        if rx.fullmatch(value):
                            bucket = out.setdefault(name, {})
                            bucket[metric] = bucket.get(metric, 0.0) + float(s["value"][1])
                            break
        self._resource_cache = (time.monotonic(), out)
        return out

    async def firing_alerts(self) -> list[dict[str, Any]]:
        if not self.alertmanager.configured:
            return []
        try:
            alerts = await self.alertmanager.alerts(silenced=False)
        except AppError as exc:
            log.warning("alertmanager_unreachable", extra={"error": exc.detail})
            return []
        return [a for a in alerts if (a.get("status") or {}).get("state") == "active"]

    async def overview(self) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        async with self.engine.connect() as conn:
            states = {r["component"]: dict(r) for r in (await conn.execute(select(component_state))).mappings()}
            open_inc = (await conn.execute(select(incidents.c.component, incidents.c.severity, func.count()).where(
                incidents.c.status != "resolved").group_by(incidents.c.component, incidents.c.severity))).all()
        up24, up7 = await self._uptime(now - timedelta(hours=24)), await self._uptime(now - timedelta(days=7))
        resources = await self.resources()
        alerts = await self.firing_alerts()
        alert_count: dict[str, int] = {}
        for a in alerts:
            comp = a.get("labels", {}).get("component") or a.get("labels", {}).get("service")
            if comp:
                alert_count[comp] = alert_count.get(comp, 0) + 1
        inc_by_comp: dict[str, int] = {}
        for comp, _sev, n in open_inc:
            if comp:
                inc_by_comp[comp] = inc_by_comp.get(comp, 0) + n
        base_status = {c.name: (states.get(c.name) or {}).get("status", "unknown") for c in self.registry.components}
        items = []
        for c in self.registry.components:
            st = states.get(c.name) or {}
            deps_down = [d for d in c.depends_on if base_status.get(d) == "down"]
            items.append(c.public() | {
                "status": _effective(base_status[c.name], deps_down), "health": base_status[c.name],
                "since": st.get("since"), "last_checked_at": st.get("last_checked_at"),
                "latency_ms": st.get("last_latency_ms"), "detail": st.get("last_detail"),
                "dependencies_down": deps_down, "uptime_24h": up24.get(c.name), "uptime_7d": up7.get(c.name),
                "resources": resources.get(c.name, {}), "open_incidents": inc_by_comp.get(c.name, 0),
                "firing_alerts": alert_count.get(c.name, 0)})
        counts: dict[str, int] = {}
        for i in items:
            counts[i["status"]] = counts.get(i["status"], 0) + 1
        critical_down = [i["name"] for i in items if i["critical"] and i["health"] == "down"]
        overall = "down" if critical_down else ("degraded" if any(
            i["status"] in ("down", "degraded", "impacted") for i in items) else "up")
        sev_counts: dict[str, int] = {}
        for _comp, sev, n in open_inc:
            sev_counts[sev] = sev_counts.get(sev, 0) + n
        return {"generated_at": now, "overall": overall, "status_counts": counts, "critical_down": critical_down,
                "open_incidents": sev_counts, "firing_alerts": len(alerts), "components": items}

    async def component(self, name: str) -> Component:
        comp = self.registry.get(name)
        if comp is None:
            raise NotFoundError("Component not found")
        return comp

    async def checks(self, name: str, limit: int) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            rows = (await conn.execute(select(component_checks).where(component_checks.c.component == name)
                                       .order_by(component_checks.c.checked_at.desc()).limit(limit))).mappings().all()
        return [dict(r) for r in rows]

    async def latency_history(self, name: str, window: str) -> list[dict[str, Any]]:
        """Probe latency / status history bucketed for charts (from myEye's own records)."""
        span, step = RANGES.get(window, RANGES["24h"])
        since = datetime.now(timezone.utc) - span
        bucket = func.to_timestamp(func.floor(func.extract("epoch", component_checks.c.checked_at) / step) * step)
        ok = func.sum(case((component_checks.c.status.in_(("up", "degraded")), 1), else_=0))
        async with self.engine.connect() as conn:
            rows = (await conn.execute(select(bucket.label("t"), func.avg(component_checks.c.latency_ms), ok,
                                              func.count()).where(
                component_checks.c.component == name, component_checks.c.checked_at >= since)
                .group_by("t").order_by("t"))).all()
        return [{"t": t, "latency_ms": round(lat, 2) if lat is not None else None,
                 "availability": round(100 * float(good) / n, 2)} for t, lat, good, n in rows]

    async def resource_history(self, name: str, metric: str, window: str) -> list[dict[str, Any]]:
        comp = await self.component(name)
        if metric not in RESOURCE_METRICS:
            raise BadRequestError(f"metric must be one of {', '.join(RESOURCE_METRICS)}")
        template = self.registry.resource_queries.get(metric)
        if not template or not comp.metrics_target:
            return []
        span, step = RANGES.get(window, RANGES["24h"])
        end = datetime.now(timezone.utc)
        query = f"sum({template.replace('{targets}', comp.metrics_target)})"
        series = await self.prometheus.range(query, end - span, end, step)
        if not series:
            return []
        return [{"t": datetime.fromtimestamp(float(ts), timezone.utc), "value": float(v)}
                for ts, v in series[0].get("values", [])]
