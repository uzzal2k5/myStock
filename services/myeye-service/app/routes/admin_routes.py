"""Admin: operator accounts, notification channels, audit log."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query

from app.core.dependencies import Container, container, require
from app.models.rbac import ROLE_PERMISSIONS, Perm
from app.schemas.requests import ChannelCreate, ChannelUpdate, OperatorCreate, OperatorUpdate
from app.services import audit

router = APIRouter(prefix="/api/v1/myeye", tags=["admin"])


@router.get("/roles")
async def roles(_: dict = Depends(require(Perm.STATUS_READ))) -> dict:
    return {"items": [{"role": r.value, "permissions": sorted(p.value for p in perms)}
                      for r, perms in ROLE_PERMISSIONS.items()]}


@router.get("/operators")
async def list_operators(_: dict = Depends(require(Perm.OPERATOR_MANAGE)), c: Container = Depends(container)) -> dict:
    return {"items": await c.operators.list()}


@router.post("/operators", status_code=201)
async def create_operator(body: OperatorCreate, op: dict = Depends(require(Perm.OPERATOR_MANAGE)),
                          c: Container = Depends(container)) -> dict:
    return await c.operators.create(op, username=body.username, display_name=body.display_name,
                                    email=body.email, role=body.role, password=body.password)


@router.patch("/operators/{operator_id}")
async def update_operator(operator_id: uuid.UUID, body: OperatorUpdate, op: dict = Depends(require(Perm.OPERATOR_MANAGE)),
                          c: Container = Depends(container)) -> dict:
    return await c.operators.update(op, operator_id, body.model_dump(exclude_unset=True))


@router.get("/channels")
async def list_channels(_: dict = Depends(require(Perm.CHANNEL_MANAGE)), c: Container = Depends(container)) -> dict:
    return {"items": await c.notifier.list_channels()}


@router.post("/channels", status_code=201)
async def create_channel(body: ChannelCreate, op: dict = Depends(require(Perm.CHANNEL_MANAGE)),
                         c: Container = Depends(container)) -> dict:
    return await c.notifier.create_channel(op, name=body.name, kind=body.kind, target=body.target,
                                           min_severity=body.min_severity, enabled=body.enabled)


@router.patch("/channels/{channel_id}")
async def update_channel(channel_id: uuid.UUID, body: ChannelUpdate, op: dict = Depends(require(Perm.CHANNEL_MANAGE)),
                         c: Container = Depends(container)) -> dict:
    return await c.notifier.update_channel(op, channel_id, body.model_dump(exclude_unset=True))


@router.delete("/channels/{channel_id}", status_code=204)
async def delete_channel(channel_id: uuid.UUID, op: dict = Depends(require(Perm.CHANNEL_MANAGE)),
                         c: Container = Depends(container)) -> None:
    await c.notifier.delete_channel(op, channel_id)


@router.post("/channels/{channel_id}/test")
async def test_channel(channel_id: uuid.UUID, op: dict = Depends(require(Perm.CHANNEL_MANAGE)),
                       c: Container = Depends(container)) -> dict:
    results = await c.notifier.notify({"kind": "test", "severity": "info", "title": "myEye test notification",
                                       "summary": f"Sent by {op['username']} from myEye."}, channel_id=channel_id)
    async with c.engine.begin() as conn:
        await audit.record(conn, actor=op["username"], actor_role=op["role"], action="channel.test",
                           target=str(channel_id), outcome="success" if all(r["ok"] for r in results) else "failure")
    return {"results": results}


@router.get("/audit")
async def audit_log(actor: str | None = None, action: str | None = None, since: datetime | None = None,
                    until: datetime | None = None, page: int = Query(1, ge=1), size: int = Query(100, ge=1, le=500),
                    _: dict = Depends(require(Perm.AUDIT_READ)), c: Container = Depends(container)) -> dict:
    async with c.engine.connect() as conn:
        items, total = await audit.search(conn, actor=actor, action=action, since=since, until=until, limit=size,
                                          offset=(page - 1) * size)
    return {"items": items, "total": total, "page": page, "size": size}
