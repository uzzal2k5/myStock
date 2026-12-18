"""Overview, component details, health checks, history, resources and service actions."""

from __future__ import annotations

from typing import Any, Literal

from common_errors import AppError
from fastapi import APIRouter, Depends, Query

from app.core.dependencies import Container, container, require
from app.models.rbac import Perm
from app.schemas.requests import ServiceActionRequest
from app.services import audit

router = APIRouter(prefix="/api/v1/myeye", tags=["status"])
Window = Literal["1h", "6h", "24h", "7d", "30d"]


@router.get("/overview")
async def overview(_: dict = Depends(require(Perm.STATUS_READ)), c: Container = Depends(container)) -> dict:
    data = await c.overview.overview()
    s = c.settings
    data["links"] = {"grafana": s.grafana_url}
    data["integrations"] = {"prometheus": c.prometheus.configured, "alertmanager": c.alertmanager.configured,
                            "loki": c.loki.configured, "orchestrator": c.actions.orchestrator.name}
    return data


@router.get("/components")
async def components(_: dict = Depends(require(Perm.STATUS_READ)), c: Container = Depends(container)) -> dict:
    return {"items": [comp.public() | {"available_actions": c.actions.available(comp.name)}
                      for comp in c.registry.components]}


@router.get("/components/{name}")
async def component(name: str, _: dict = Depends(require(Perm.STATUS_READ)),
                    c: Container = Depends(container)) -> dict[str, Any]:
    comp = await c.overview.component(name)
    try:
        runtime = await c.actions.orchestrator.status(comp)
    except AppError as exc:
        runtime = {"runtime": c.actions.orchestrator.name, "error": exc.detail}
    overview = next(i for i in (await c.overview.overview())["components"] if i["name"] == name)
    return overview | {"runtime_status": runtime, "available_actions": c.actions.available(name),
                       "dependents": c.registry.dependents_of(name),
                       "recent_checks": await c.overview.checks(name, 20),
                       "recent_actions": await c.actions.history(name, 10)}


@router.get("/components/{name}/history")
async def history(name: str, window: Window = "24h", _: dict = Depends(require(Perm.STATUS_READ)),
                  c: Container = Depends(container)) -> dict:
    await c.overview.component(name)
    return {"component": name, "window": window, "points": await c.overview.latency_history(name, window)}


@router.get("/components/{name}/resources")
async def resources(name: str, metric: str = "cpu_cores", window: Window = "24h",
                    _: dict = Depends(require(Perm.STATUS_READ)), c: Container = Depends(container)) -> dict:
    return {"component": name, "metric": metric, "window": window,
            "points": await c.overview.resource_history(name, metric, window)}


@router.post("/components/{name}/health-check")
async def run_health_check(name: str, op: dict = Depends(require(Perm.HEALTHCHECK_RUN)),
                           c: Container = Depends(container)) -> dict:
    comp = await c.overview.component(name)
    result = await c.monitor.check_now(comp)
    async with c.engine.begin() as conn:
        await audit.record(conn, actor=op["username"], actor_role=op["role"], action="service.health_check",
                           target=name, detail=result.as_dict() if result else {"status": "no probe"})
    return {"component": name, "result": result.as_dict() if result else None}


@router.post("/health-check")
async def run_all_health_checks(op: dict = Depends(require(Perm.HEALTHCHECK_RUN)),
                                c: Container = Depends(container)) -> dict:
    results = {}
    for comp in c.registry.components:
        r = await c.monitor.check_now(comp)
        results[comp.name] = r.as_dict() if r else None
    async with c.engine.begin() as conn:
        await audit.record(conn, actor=op["username"], actor_role=op["role"], action="service.health_check",
                           target="*", detail={"down": [k for k, v in results.items() if v and v["status"] == "down"]})
    return {"results": results}


@router.post("/components/{name}/actions")
async def service_action(name: str, body: ServiceActionRequest, op: dict = Depends(require(Perm.ACTION_EXECUTE)),
                         c: Container = Depends(container)) -> dict:
    return await c.actions.execute(op, name, body.action, body.reason, body.replicas)


@router.get("/actions")
async def action_history(component: str | None = None, limit: int = Query(50, ge=1, le=500),
                         _: dict = Depends(require(Perm.STATUS_READ)), c: Container = Depends(container)) -> dict:
    return {"items": await c.actions.history(component, limit)}
