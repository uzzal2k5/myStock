"""Append-only audit trail of every sign-in, change and operational action in myEye."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from platform_logger import request_context
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.models.db.tables import audit_log

_SECRET_KEYS = {"password", "target", "token", "secret", "webhook_url", "smtp_password"}


def _scrub(detail: dict[str, Any] | None) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in (detail or {}).items():
        if key.lower() in _SECRET_KEYS:
            clean[key] = "***"
        elif isinstance(value, dict):
            clean[key] = _scrub(value)
        else:
            clean[key] = value
    return clean


async def record(conn: AsyncConnection, *, actor: str, action: str, target: str | None = None,
                 actor_role: str | None = None, outcome: str = "success",
                 detail: dict[str, Any] | None = None) -> None:
    ctx = request_context()
    await conn.execute(audit_log.insert().values(
        at=datetime.now(timezone.utc), actor=actor[:64], actor_role=actor_role, action=action[:64],
        target=(target or None) and target[:200], outcome=outcome, detail=_scrub(detail),
        client_ip=ctx["source_ip"], user_agent=ctx["user_agent"], correlation_id=ctx["correlation_id"]))


async def search(conn: AsyncConnection, *, actor: str | None, action: str | None, since: datetime | None,
                 until: datetime | None, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
    conds = []
    if actor:
        conds.append(audit_log.c.actor == actor)
    if action:
        conds.append(audit_log.c.action.like(f"{action}%"))
    if since:
        conds.append(audit_log.c.at >= since)
    if until:
        conds.append(audit_log.c.at < until)
    where = and_(*conds) if conds else None
    stmt = select(audit_log).order_by(audit_log.c.at.desc(), audit_log.c.id.desc()).limit(limit).offset(offset)
    count = select(func.count()).select_from(audit_log)
    if where is not None:
        stmt, count = stmt.where(where), count.where(where)
    rows = (await conn.execute(stmt)).mappings().all()
    total = (await conn.execute(count)).scalar_one()
    return [dict(r) for r in rows], total
