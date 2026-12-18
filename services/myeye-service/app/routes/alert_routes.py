"""Alerts and silences (Alertmanager), thresholds, logs (Loki) and the Alertmanager webhook."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from common_errors import BadRequestError, UnauthorizedError
from fastapi import APIRouter, Depends, Query, Request

from app.core.dependencies import Container, container, require
from app.core.security import constant_time_equals
from app.models.rbac import Perm
from app.schemas.requests import SilenceCreate, ThresholdUpdate
from app.services import audit

router = APIRouter(prefix="/api/v1/myeye", tags=["alerts"])


def _alert_view(a: dict[str, Any]) -> dict[str, Any]:
    labels, ann = a.get("labels", {}), a.get("annotations", {})
    return {"fingerprint": a.get("fingerprint"), "alertname": labels.get("alertname"),
            "severity": labels.get("severity", "warning"),
            "component": labels.get("component") or labels.get("service"),
            "summary": ann.get("summary"), "description": ann.get("description"),
            "runbook": ann.get("runbook"), "starts_at": a.get("startsAt"), "state": (a.get("status") or {}).get("state"),
            "silenced_by": (a.get("status") or {}).get("silencedBy", []), "labels": labels}


@router.get("/alerts")
async def alerts(_: dict = Depends(require(Perm.ALERT_READ)), c: Container = Depends(container)) -> dict:
    items = [_alert_view(a) for a in await c.alertmanager.alerts()]
    order = {"critical": 0, "warning": 1, "info": 2}
    items.sort(key=lambda a: (order.get(a["severity"], 3), a["starts_at"] or ""))
    return {"items": items}


@router.get("/silences")
async def silences(_: dict = Depends(require(Perm.ALERT_READ)), c: Container = Depends(container)) -> dict:
    items = [s for s in await c.alertmanager.silences() if (s.get("status") or {}).get("state") != "expired"]
    return {"items": items}


@router.post("/silences", status_code=201)
async def create_silence(body: SilenceCreate, op: dict = Depends(require(Perm.ALERT_SILENCE)),
                         c: Container = Depends(container)) -> dict:
    matchers = []
    if body.alertname:
        matchers.append({"name": "alertname", "value": body.alertname, "isRegex": False, "isEqual": True})
    if body.component:
        matchers.append({"name": "component", "value": body.component, "isRegex": False, "isEqual": True})
    if not matchers:
        raise BadRequestError("Silence needs an alert name or a component")
    now = datetime.now(timezone.utc)
    sid = await c.alertmanager.create_silence(matchers, now, now + timedelta(hours=body.hours),
                                              f"myEye:{op['username']}", body.comment)
    async with c.engine.begin() as conn:
        await audit.record(conn, actor=op["username"], actor_role=op["role"], action="alert.silence",
                           target=body.alertname or body.component,
                           detail={"silence_id": sid, "hours": body.hours, "comment": body.comment,
                                   "component": body.component, "alertname": body.alertname})
    return {"silence_id": sid}


@router.delete("/silences/{silence_id}", status_code=204)
async def expire_silence(silence_id: str, op: dict = Depends(require(Perm.ALERT_SILENCE)),
                         c: Container = Depends(container)) -> None:
    if not all(ch.isalnum() or ch == "-" for ch in silence_id):
        raise BadRequestError("Invalid silence ID")
    await c.alertmanager.expire_silence(silence_id)
    async with c.engine.begin() as conn:
        await audit.record(conn, actor=op["username"], actor_role=op["role"], action="alert.unsilence",
                           target=silence_id)


@router.get("/thresholds")
async def thresholds(_: dict = Depends(require(Perm.ALERT_READ)), c: Container = Depends(container)) -> dict:
    return {"items": await c.thresholds.list()}


@router.put("/thresholds/{key}")
async def set_threshold(key: str, body: ThresholdUpdate, op: dict = Depends(require(Perm.THRESHOLD_MANAGE)),
                        c: Container = Depends(container)) -> dict:
    result = await c.thresholds.set(op, key, body.value)
    await c.monitor.refresh_gauges()
    return result


@router.get("/logs")
async def search_logs(service: list[str] = Query(default=[]), level: list[str] = Query(default=[]),
                      contains: str | None = Query(None, max_length=200),
                      exclude: str | None = Query(None, max_length=200),
                      regex: str | None = Query(None, max_length=200),
                      correlation_id: str | None = Query(None, max_length=64),
                      start: datetime | None = Query(None, alias="from"), end: datetime | None = Query(None, alias="to"),
                      limit: int = Query(200, ge=1, le=2000), op: dict = Depends(require(Perm.LOG_READ)),
                      c: Container = Depends(container)) -> dict:
    result = await c.logs.search(services=service, levels=level, contains=contains, correlation_id=correlation_id,
                                 exclude=exclude, regex=regex, start=start, end=end, limit=limit)
    async with c.engine.begin() as conn:  # who looked at which logs (they may hold tenant data)
        await audit.record(conn, actor=op["username"], actor_role=op["role"], action="log.search",
                           target=",".join(service)[:200] or "*", detail={"query": result["query"]})
    return result


@router.get("/logs/services")
async def log_services(_: dict = Depends(require(Perm.LOG_READ)), c: Container = Depends(container)) -> dict:
    return {"items": await c.logs.services()}


@router.post("/webhooks/alertmanager", include_in_schema=False)
async def alertmanager_webhook(request: Request, c: Container = Depends(container)) -> dict:
    """Called by Alertmanager with ``Authorization: Bearer <MYEYE_WEBHOOK_TOKEN>``."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not constant_time_equals(token.strip(), c.settings.webhook_token):
        raise UnauthorizedError("Invalid webhook token")
    payload = await request.json()
    if not isinstance(payload, dict):
        raise BadRequestError("Expected an Alertmanager webhook payload")
    return await c.incidents.ingest_alertmanager(payload)


alertmanager_webhook.__rbac__ = "webhook-token"  # type: ignore[attr-defined]
