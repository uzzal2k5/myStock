"""Thresholds and maintenance windows (admin / operator managed, audited)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from common_errors import BadRequestError, NotFoundError
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models.components import Registry
from app.models.db.tables import maintenance_windows, thresholds
from app.models.thresholds import SPECS, THRESHOLDS
from app.services import audit


class ThresholdService:
    def __init__(self, engine: AsyncEngine):
        self.engine = engine

    async def list(self) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            stored = {r["key"]: r for r in (await conn.execute(select(thresholds))).mappings().all()}
        out = []
        for spec in THRESHOLDS:
            row = stored.get(spec.key)
            out.append({"key": spec.key, "value": row["value"] if row else spec.default, "default": spec.default,
                        "unit": spec.unit, "min": spec.minimum, "max": spec.maximum,
                        "description": spec.description, "updated_at": row["updated_at"] if row else None,
                        "updated_by": row["updated_by"] if row else None})
        return out

    async def set(self, actor: dict[str, Any], key: str, value: float) -> dict[str, Any]:
        spec = SPECS.get(key)
        if spec is None:
            raise NotFoundError("Unknown threshold")
        if not spec.minimum <= value <= spec.maximum:
            raise BadRequestError(f"{key} must be between {spec.minimum:g} and {spec.maximum:g}")
        now = datetime.now(timezone.utc)
        async with self.engine.begin() as conn:
            old = (await conn.execute(select(thresholds.c.value).where(thresholds.c.key == key))).scalar()
            values = {"value": value, "updated_at": now, "updated_by": actor["username"]}
            await conn.execute(pg_insert(thresholds).values(key=key, **values).on_conflict_do_update(
                index_elements=[thresholds.c.key], set_=values))
            await audit.record(conn, actor=actor["username"], actor_role=actor["role"], action="threshold.update",
                               target=key, detail={"from": old if old is not None else spec.default, "to": value})
        return next(t for t in await self.list() if t["key"] == key)


class MaintenanceService:
    def __init__(self, engine: AsyncEngine, registry: Registry):
        self.engine = engine
        self.registry = registry

    async def list(self, include_past: bool) -> list[dict[str, Any]]:
        stmt = select(maintenance_windows).order_by(maintenance_windows.c.starts_at.desc()).limit(200)
        if not include_past:
            stmt = stmt.where(maintenance_windows.c.ends_at > datetime.now(timezone.utc))
        async with self.engine.connect() as conn:
            return [dict(r) for r in (await conn.execute(stmt)).mappings().all()]

    async def create(self, actor: dict[str, Any], *, component: str | None, starts_at: datetime, ends_at: datetime,
                     reason: str) -> dict[str, Any]:
        if component and self.registry.get(component) is None:
            raise NotFoundError("Component not found")
        if ends_at <= starts_at:
            raise BadRequestError("The window must end after it starts")
        if (ends_at - starts_at).days > 7:
            raise BadRequestError("A maintenance window can last at most 7 days")
        row = dict(id=uuid.uuid4(), component=component, starts_at=starts_at, ends_at=ends_at, reason=reason.strip(),
                   created_by=actor["username"], created_at=datetime.now(timezone.utc))
        async with self.engine.begin() as conn:
            await conn.execute(maintenance_windows.insert().values(**row))
            await audit.record(conn, actor=actor["username"], actor_role=actor["role"], action="maintenance.create",
                               target=component or "*", detail={"starts_at": starts_at.isoformat(),
                                                                "ends_at": ends_at.isoformat(), "reason": reason})
        return row

    async def delete(self, actor: dict[str, Any], window_id: uuid.UUID) -> None:
        async with self.engine.begin() as conn:
            row = (await conn.execute(delete(maintenance_windows).where(maintenance_windows.c.id == window_id)
                                      .returning(maintenance_windows.c.component))).first()
            if row is None:
                raise NotFoundError("Maintenance window not found")
            await audit.record(conn, actor=actor["username"], actor_role=actor["role"], action="maintenance.delete",
                               target=row[0] or "*", detail={"id": str(window_id)})
