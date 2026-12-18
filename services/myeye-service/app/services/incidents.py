"""Incident lifecycle (open -> acknowledged -> resolved) fed by probes, Alertmanager and operators."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from common_errors import InvalidStateTransitionError, NotFoundError
from sqlalchemy import and_, func, select, true, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.models.components import Registry
from app.models.db.tables import incident_events, incidents
from app.services import audit
from app.services.notifications import Notifier

SEVERITIES = ("critical", "warning", "info")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _event(row: dict[str, Any], kind: str) -> dict[str, Any]:
    return {"kind": kind, "incident_id": row["id"], "title": row["title"], "severity": row["severity"],
            "component": row.get("component"), "summary": row.get("summary"), "source": row["source"],
            "at": _now().isoformat()}


async def add_event(conn: AsyncConnection, incident_id: uuid.UUID, actor: str, kind: str,
                    note: str | None = None) -> None:
    await conn.execute(incident_events.insert().values(incident_id=incident_id, at=_now(), actor=actor[:64],
                                                       kind=kind, note=note))


async def open_incident(conn: AsyncConnection, *, fingerprint: str | None, title: str, severity: str,
                        source: str, component: str | None, summary: str | None, labels: dict[str, Any] | None,
                        actor: str, opened_at: datetime | None = None) -> tuple[dict[str, Any], bool]:
    """Opens an incident, or returns the unresolved one that already has this fingerprint."""
    if fingerprint:
        existing = (await conn.execute(select(incidents).where(
            incidents.c.fingerprint == fingerprint, incidents.c.status != "resolved"))).mappings().first()
        if existing:
            return dict(existing), False
    row = dict(id=uuid.uuid4(), title=title[:300], severity=severity if severity in SEVERITIES else "warning",
               status="open", source=source, component=component, fingerprint=fingerprint, summary=summary,
               labels=labels or {}, opened_at=opened_at or _now())
    await conn.execute(incidents.insert().values(**row))
    await add_event(conn, row["id"], actor, "opened", summary)
    return row, True


async def resolve_fingerprint(conn: AsyncConnection, fingerprint: str, actor: str,
                              note: str | None = None) -> dict[str, Any] | None:
    row = (await conn.execute(select(incidents).where(
        incidents.c.fingerprint == fingerprint, incidents.c.status != "resolved").with_for_update())
    ).mappings().first()
    if row is None:
        return None
    now = _now()
    await conn.execute(update(incidents).where(incidents.c.id == row["id"]).values(
        status="resolved", resolved_at=now, resolved_by=actor[:64]))
    await add_event(conn, row["id"], actor, "resolved", note)
    return dict(row) | {"status": "resolved", "resolved_at": now}


class IncidentService:
    def __init__(self, engine: AsyncEngine, notifier: Notifier, registry: Registry | None = None):
        self.engine = engine
        self.notifier = notifier
        self.registry = registry

    def _component(self, name: str | None) -> str | None:
        return self.registry.resolve(name) if self.registry else name

    async def list(self, *, status: str | None, component: str | None, severity: str | None,
                   since: datetime | None, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
        conds = []
        if status == "unresolved":
            conds.append(incidents.c.status != "resolved")
        elif status:
            conds.append(incidents.c.status == status)
        if component:
            conds.append(incidents.c.component == component)
        if severity:
            conds.append(incidents.c.severity == severity)
        if since:
            conds.append(incidents.c.opened_at >= since)
        where = and_(*conds) if conds else true()
        async with self.engine.connect() as conn:
            rows = (await conn.execute(select(incidents).where(where).order_by(incidents.c.opened_at.desc())
                                       .limit(limit).offset(offset))).mappings().all()
            total = (await conn.execute(select(func.count()).select_from(incidents).where(where))).scalar_one()
        return [self._out(r) for r in rows], total

    @staticmethod
    def _out(row: Any) -> dict[str, Any]:
        out = dict(row)
        end = out.get("resolved_at") or _now()
        out["duration_seconds"] = int((end - out["opened_at"]).total_seconds())
        return out

    async def get(self, incident_id: uuid.UUID) -> dict[str, Any]:
        async with self.engine.connect() as conn:
            row = (await conn.execute(select(incidents).where(incidents.c.id == incident_id))).mappings().first()
            if row is None:
                raise NotFoundError("Incident not found")
            events = (await conn.execute(select(incident_events).where(incident_events.c.incident_id == incident_id)
                                         .order_by(incident_events.c.at, incident_events.c.id))).mappings().all()
        return self._out(row) | {"events": [dict(e) for e in events]}

    async def create_manual(self, actor: dict[str, Any], *, title: str, severity: str, component: str | None,
                            summary: str | None) -> dict[str, Any]:
        async with self.engine.begin() as conn:
            row, _ = await open_incident(conn, fingerprint=None, title=title, severity=severity, source="manual",
                                         component=component, summary=summary, labels={}, actor=actor["username"])
            await audit.record(conn, actor=actor["username"], actor_role=actor["role"], action="incident.create",
                               target=str(row["id"]), detail={"title": title, "severity": severity})
        self.notifier.notify_later(_event(row, "incident.opened"))
        return await self.get(row["id"])

    async def transition(self, actor: dict[str, Any], incident_id: uuid.UUID, action: str,
                         note: str | None) -> dict[str, Any]:
        now = _now()
        async with self.engine.begin() as conn:
            row = (await conn.execute(select(incidents).where(incidents.c.id == incident_id).with_for_update())
                   ).mappings().first()
            if row is None:
                raise NotFoundError("Incident not found")
            if action == "acknowledge":
                if row["status"] != "open":
                    raise InvalidStateTransitionError(f"Cannot acknowledge an incident that is {row['status']}")
                values = {"status": "acknowledged", "acknowledged_at": now, "acknowledged_by": actor["username"]}
            elif action == "resolve":
                if row["status"] == "resolved":
                    raise InvalidStateTransitionError("Incident is already resolved")
                values = {"status": "resolved", "resolved_at": now, "resolved_by": actor["username"]}
            elif action == "reopen":
                if row["status"] != "resolved":
                    raise InvalidStateTransitionError("Only resolved incidents can be reopened")
                values = {"status": "open", "resolved_at": None, "resolved_by": None}
            else:  # note
                values = {}
            if values:
                await conn.execute(update(incidents).where(incidents.c.id == incident_id).values(**values))
            kind = {"acknowledge": "acknowledged", "resolve": "resolved", "reopen": "reopened"}.get(action, "note")
            await add_event(conn, incident_id, actor["username"], kind, note)
            await audit.record(conn, actor=actor["username"], actor_role=actor["role"], action=f"incident.{action}",
                               target=str(incident_id), detail={"note": note} if note else {})
        if action in ("acknowledge", "resolve"):
            self.notifier.notify_later(_event(dict(row) | values, f"incident.{kind}"))
        return await self.get(incident_id)

    async def ingest_alertmanager(self, payload: dict[str, Any]) -> dict[str, int]:
        """Alertmanager webhook (v4 payload): firing alerts open incidents, resolved alerts close them."""
        opened = resolved = 0
        events: list[dict[str, Any]] = []
        async with self.engine.begin() as conn:
            for alert in payload.get("alerts", []):
                labels = alert.get("labels", {}) or {}
                ann = alert.get("annotations", {}) or {}
                fingerprint = "alert:" + (alert.get("fingerprint") or labels.get("alertname", "unknown"))
                if alert.get("status") == "resolved":
                    row = await resolve_fingerprint(conn, fingerprint, "alertmanager", "Alert resolved")
                    if row:
                        resolved += 1
                        events.append(_event(row, "incident.resolved"))
                    continue
                starts = alert.get("startsAt")
                try:
                    opened_at = datetime.fromisoformat(starts.replace("Z", "+00:00")) if starts else None
                except ValueError:
                    opened_at = None
                title = ann.get("summary") or labels.get("alertname", "Alert")
                row, created = await open_incident(
                    conn, fingerprint=fingerprint[:200], title=title, severity=labels.get("severity", "warning"),
                    source="alert", component=self._component(labels.get("component") or labels.get("service")),
                    summary=ann.get("description"), labels=labels, actor="alertmanager", opened_at=opened_at)
                if created:
                    opened += 1
                    events.append(_event(row, "incident.opened"))
        for ev in events:
            self.notifier.notify_later(ev)
        return {"opened": opened, "resolved": resolved}
