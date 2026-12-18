"""Incidents, downtime records, SLA reports and maintenance windows."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from common_errors import BadRequestError
from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse

from app.core.dependencies import Container, container, require
from app.models.rbac import Perm
from app.schemas.requests import IncidentAction, IncidentCreate, MaintenanceCreate

router = APIRouter(prefix="/api/v1/myeye", tags=["incidents"])


def _period(start: datetime | None, end: datetime | None, default_days: int = 30) -> tuple[datetime, datetime]:
    end = end or datetime.now(timezone.utc)
    start = start or end - timedelta(days=default_days)
    if start.tzinfo is None or end.tzinfo is None:
        raise BadRequestError("Dates need a time zone, for example 2026-12-01T00:00:00Z")
    if end <= start:
        raise BadRequestError("'to' must be after 'from'")
    if end - start > timedelta(days=400):
        raise BadRequestError("Reports cover at most 400 days")
    return start, end


@router.get("/incidents")
async def list_incidents(status: Literal["open", "acknowledged", "resolved", "unresolved"] | None = None,
                         component: str | None = None, severity: str | None = None, since: datetime | None = None,
                         page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
                         _: dict = Depends(require(Perm.INCIDENT_READ)), c: Container = Depends(container)) -> dict:
    items, total = await c.incidents.list(status=status, component=component, severity=severity, since=since,
                                          limit=size, offset=(page - 1) * size)
    return {"items": items, "total": total, "page": page, "size": size}


@router.post("/incidents", status_code=201)
async def create_incident(body: IncidentCreate, op: dict = Depends(require(Perm.INCIDENT_MANAGE)),
                          c: Container = Depends(container)) -> dict:
    if body.component and c.registry.get(body.component) is None:
        raise BadRequestError("Unknown component")
    return await c.incidents.create_manual(op, title=body.title, severity=body.severity, component=body.component,
                                           summary=body.summary)


@router.get("/incidents/{incident_id}")
async def get_incident(incident_id: uuid.UUID, _: dict = Depends(require(Perm.INCIDENT_READ)),
                       c: Container = Depends(container)) -> dict:
    return await c.incidents.get(incident_id)


@router.post("/incidents/{incident_id}/events")
async def incident_event(incident_id: uuid.UUID, body: IncidentAction, op: dict = Depends(require(Perm.INCIDENT_MANAGE)),
                         c: Container = Depends(container)) -> dict:
    if body.action == "note" and not body.note:
        raise BadRequestError("A note needs text")
    return await c.incidents.transition(op, incident_id, body.action, body.note)


@router.get("/downtimes")
async def list_downtimes(start: datetime | None = Query(None, alias="from"), end: datetime | None = Query(None, alias="to"),
                         component: str | None = None, limit: int = Query(200, ge=1, le=1000),
                         _: dict = Depends(require(Perm.SLA_READ)), c: Container = Depends(container)) -> dict:
    s, e = _period(start, end)
    return {"items": await c.sla.downtime_records(s, e, component, limit)}


@router.get("/sla")
async def sla_report(start: datetime | None = Query(None, alias="from"), end: datetime | None = Query(None, alias="to"),
                     component: str | None = None, format: Literal["json", "csv"] = "json",
                     _: dict = Depends(require(Perm.SLA_READ)), c: Container = Depends(container)):
    s, e = _period(start, end)
    if component and c.registry.get(component) is None:
        raise BadRequestError("Unknown component")
    report = await c.sla.report(s, e, component)
    if format == "csv":
        name = f"myeye-sla-{s:%Y%m%d}-{e:%Y%m%d}.csv"
        return PlainTextResponse(c.sla.to_csv(report), media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="{name}"'})
    return report


@router.get("/maintenance")
async def list_maintenance(include_past: bool = False, _: dict = Depends(require(Perm.STATUS_READ)),
                           c: Container = Depends(container)) -> dict:
    return {"items": await c.maintenance.list(include_past)}


@router.post("/maintenance", status_code=201)
async def create_maintenance(body: MaintenanceCreate, op: dict = Depends(require(Perm.MAINTENANCE_MANAGE)),
                             c: Container = Depends(container)) -> dict:
    return await c.maintenance.create(op, component=body.component, starts_at=body.starts_at,
                                      ends_at=body.ends_at, reason=body.reason)


@router.delete("/maintenance/{window_id}", status_code=204)
async def delete_maintenance(window_id: uuid.UUID, op: dict = Depends(require(Perm.MAINTENANCE_MANAGE)),
                             c: Container = Depends(container)) -> None:
    await c.maintenance.delete(op, window_id)
