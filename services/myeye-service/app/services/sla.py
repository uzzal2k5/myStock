"""Availability and SLA reports from recorded downtime, excluding planned maintenance windows."""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models.components import Registry
from app.models.db.tables import component_checks, downtimes, incidents, maintenance_windows


def _merge(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    merged: list[tuple[datetime, datetime]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _overlap(a: list[tuple[datetime, datetime]], b: list[tuple[datetime, datetime]]) -> float:
    total = 0.0
    for s1, e1 in a:
        for s2, e2 in b:
            lo, hi = max(s1, s2), min(e1, e2)
            if hi > lo:
                total += (hi - lo).total_seconds()
    return total


def _seconds(intervals: list[tuple[datetime, datetime]]) -> float:
    return sum((e - s).total_seconds() for s, e in intervals)


class SlaService:
    def __init__(self, engine: AsyncEngine, registry: Registry):
        self.engine = engine
        self.registry = registry

    async def report(self, start: datetime, end: datetime, component: str | None = None) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        end = min(end, now)
        names = [component] if component else self.registry.names()
        async with self.engine.connect() as conn:
            dt_rows = (await conn.execute(select(downtimes).where(
                downtimes.c.component.in_(names), downtimes.c.started_at < end,
                or_(downtimes.c.ended_at.is_(None), downtimes.c.ended_at > start)))).mappings().all()
            mw_rows = (await conn.execute(select(maintenance_windows).where(
                maintenance_windows.c.starts_at < end, maintenance_windows.c.ends_at > start))).mappings().all()
            inc_rows = (await conn.execute(select(incidents.c.component, incidents.c.severity, func.count()).where(
                incidents.c.opened_at >= start, incidents.c.opened_at < end, incidents.c.component.in_(names))
                .group_by(incidents.c.component, incidents.c.severity))).all()
            first_checks = dict((await conn.execute(select(component_checks.c.component,
                                                           func.min(component_checks.c.checked_at))
                                                    .where(component_checks.c.component.in_(names))
                                                    .group_by(component_checks.c.component))).all())
        rows = []
        for name in names:
            comp = self.registry.get(name)
            if comp is None:
                continue
            # Measure only from when monitoring of the component began.
            observed_from = max(start, first_checks.get(name) or end)
            period = [(observed_from, end)] if end > observed_from else []
            maint = _merge([(max(m["starts_at"], observed_from), min(m["ends_at"], end)) for m in mw_rows
                            if (m["component"] in (None, name)) and min(m["ends_at"], end) > max(m["starts_at"],
                                                                                                observed_from)])
            outages = [(max(d["started_at"], observed_from), min(d["ended_at"] or now, end)) for d in dt_rows
                       if d["component"] == name]
            outages = _merge([(s, e) for s, e in outages if e > s])
            measured = _seconds(period) - _seconds(maint)
            down = _seconds(outages) - _overlap(outages, maint)
            availability = None if measured <= 0 else round(100 * (1 - down / measured), 4)
            durations = [(min(d["ended_at"], end) - max(d["started_at"], start)).total_seconds()
                         for d in dt_rows if d["component"] == name and d["ended_at"] is not None]
            counts = {sev: n for comp_name, sev, n in inc_rows if comp_name == name}
            budget = measured * (1 - comp.sla_target / 100) if measured > 0 else 0
            rows.append({
                "component": name, "display_name": comp.display_name, "group": comp.group, "critical": comp.critical,
                "sla_target": comp.sla_target, "availability": availability,
                "met": None if availability is None else availability >= comp.sla_target,
                "measured_seconds": int(measured), "downtime_seconds": int(max(down, 0)),
                "maintenance_seconds": int(_seconds(maint)), "outages": len(outages),
                "mttr_seconds": int(sum(durations) / len(durations)) if durations else None,
                "error_budget_seconds": int(budget), "error_budget_remaining_seconds": int(budget - max(down, 0)),
                "incidents": {"critical": counts.get("critical", 0), "warning": counts.get("warning", 0),
                              "info": counts.get("info", 0)},
            })
        scored = [r for r in rows if r["availability"] is not None]
        return {"from": start, "to": end, "components": rows,
                "summary": {"components": len(rows), "met": sum(1 for r in scored if r["met"]),
                            "breached": sum(1 for r in scored if not r["met"]),
                            "total_downtime_seconds": sum(r["downtime_seconds"] for r in rows),
                            "outages": sum(r["outages"] for r in rows)}}

    async def downtime_records(self, start: datetime, end: datetime, component: str | None,
                               limit: int) -> list[dict[str, Any]]:
        conds = [downtimes.c.started_at < end, or_(downtimes.c.ended_at.is_(None), downtimes.c.ended_at > start)]
        if component:
            conds.append(downtimes.c.component == component)
        async with self.engine.connect() as conn:
            rows = (await conn.execute(select(downtimes).where(and_(*conds))
                                       .order_by(downtimes.c.started_at.desc()).limit(limit))).mappings().all()
        now = datetime.now(timezone.utc)
        return [dict(r) | {"duration_seconds": int(((r["ended_at"] or now) - r["started_at"]).total_seconds())}
                for r in rows]

    @staticmethod
    def to_csv(report: dict[str, Any]) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["component", "group", "critical", "sla_target_%", "availability_%", "met",
                         "downtime_s", "maintenance_s", "outages", "mttr_s", "error_budget_remaining_s",
                         "critical_incidents", "warning_incidents"])
        for r in report["components"]:
            writer.writerow([r["component"], r["group"], r["critical"], r["sla_target"], r["availability"], r["met"],
                             r["downtime_seconds"], r["maintenance_seconds"], r["outages"], r["mttr_seconds"],
                             r["error_budget_remaining_seconds"], r["incidents"]["critical"],
                             r["incidents"]["warning"]])
        return buf.getvalue()
