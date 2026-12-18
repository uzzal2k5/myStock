"""Controlled operational actions (restart, redeploy, scale) with RBAC, reason, cooldown and audit.

Every request is recorded in service_actions and the audit log whatever the outcome, and noted on
the component's open incidents so the incident timeline shows what operators did.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from common_errors import AppError, BadRequestError, ConflictError, NotFoundError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models.components import Registry
from app.models.db.tables import incidents, service_actions
from app.services import audit
from app.services.incidents import add_event
from app.services.orchestrators.base import Orchestrator


class ActionService:
    def __init__(self, engine: AsyncEngine, registry: Registry, orchestrator: Orchestrator, cooldown_seconds: int):
        self.engine = engine
        self.registry = registry
        self.orchestrator = orchestrator
        self.cooldown = timedelta(seconds=cooldown_seconds)

    def available(self, name: str) -> list[str]:
        comp = self.registry.get(name)
        if comp is None:
            return []
        return [a for a in comp.actions if a in self.orchestrator.supported_actions]

    async def execute(self, actor: dict[str, Any], name: str, action: str, reason: str,
                      replicas: int | None = None) -> dict[str, Any]:
        comp = self.registry.get(name)
        if comp is None:
            raise NotFoundError("Component not found")
        params: dict[str, Any] = {"replicas": replicas} if action == "scale" else {}
        rejection: str | None = None
        if action not in comp.actions:
            rejection = f"'{action}' is not allowed for {comp.display_name}"
        elif action not in self.orchestrator.supported_actions:
            rejection = f"'{action}' is not supported by the {self.orchestrator.name} runtime"
        elif action == "scale" and (replicas is None or not comp.scale_min <= replicas <= comp.scale_max):
            rejection = f"replicas must be between {comp.scale_min} and {comp.scale_max}"
        elif len(reason.strip()) < 10:
            rejection = "a reason of at least 10 characters is required"
        else:
            async with self.engine.connect() as conn:
                last = (await conn.execute(select(service_actions.c.requested_at).where(
                    service_actions.c.component == name, service_actions.c.status == "succeeded",
                    service_actions.c.action != "scale").order_by(service_actions.c.requested_at.desc()).limit(1))
                ).scalar()
            if last and action != "scale" and datetime.now(timezone.utc) - last < self.cooldown:
                wait = int((self.cooldown - (datetime.now(timezone.utc) - last)).total_seconds())
                rejection = f"another action ran recently; try again in {wait}s"
        if rejection:
            await self._log(actor, name, action, params, reason, "rejected", rejection)
            raise (BadRequestError if "reason" in rejection or "replicas" in rejection else ConflictError)(
                f"Action refused: {rejection}")
        try:
            if action == "restart":
                result = await self.orchestrator.restart(comp)
            elif action == "redeploy":
                result = await self.orchestrator.redeploy(comp)
            else:
                result = await self.orchestrator.scale(comp, int(replicas or 0))
        except AppError as exc:
            await self._log(actor, name, action, params, reason, "failed", exc.detail)
            raise
        return await self._log(actor, name, action, params, reason, "succeeded", result)

    async def _log(self, actor: dict[str, Any], name: str, action: str, params: dict[str, Any], reason: str,
                   status: str, result: str) -> dict[str, Any]:
        row = dict(id=uuid.uuid4(), component=name, action=action, params=params, reason=reason.strip()[:2000],
                   requested_by=actor["username"], requested_at=datetime.now(timezone.utc), status=status,
                   result=result[:2000])
        async with self.engine.begin() as conn:
            await conn.execute(service_actions.insert().values(**row))
            await audit.record(conn, actor=actor["username"], actor_role=actor["role"], action=f"service.{action}",
                               target=name, outcome={"succeeded": "success"}.get(status, status),
                               detail={"reason": row["reason"], "result": row["result"], **params})
            open_ids = (await conn.execute(select(incidents.c.id).where(
                incidents.c.component == name, incidents.c.status != "resolved"))).scalars().all()
            for incident_id in open_ids:
                await add_event(conn, incident_id, actor["username"], f"action.{action}",
                                f"{status}: {row['result']} (reason: {row['reason']})")
        return row

    async def history(self, name: str | None, limit: int) -> list[dict[str, Any]]:
        stmt = select(service_actions).order_by(service_actions.c.requested_at.desc()).limit(limit)
        if name:
            stmt = stmt.where(service_actions.c.component == name)
        async with self.engine.connect() as conn:
            return [dict(r) for r in (await conn.execute(stmt)).mappings().all()]
