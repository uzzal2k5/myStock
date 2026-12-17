from __future__ import annotations

import uuid
from datetime import datetime, timezone

from typing import Any

from platform_logger import request_context
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tenant_setting import TenantSetting
from app.models.config_audit import ConfigAuditEntry
from app.services.repositories.interfaces import ConfigAuditRepository, SettingsRepository
from app.models.db.settings_models import ConfigAuditModel as A, TenantSettingModel as M

_FIELDS = ("tenant_id", "setting_id", "category", "config_key", "config_value", "is_secret", "updated_by",
           "created_at", "updated_at")


def _entity(row: M) -> TenantSetting:
    return TenantSetting(**{f: getattr(row, f) for f in _FIELDS})


class PostgresSettingsRepository(SettingsRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    async def get(self, category: str, key: str) -> TenantSetting | None:
        row = await self.s.scalar(select(M).where(M.tenant_id == self.t, M.category == category,
                                                  M.config_key == key))
        return _entity(row) if row else None

    async def upsert(self, setting: TenantSetting) -> TenantSetting:
        now = datetime.now(timezone.utc)
        stmt = insert(M).values(**{f: getattr(setting, f) for f in _FIELDS}).on_conflict_do_update(
            index_elements=[M.tenant_id, M.category, M.config_key],
            set_={"config_value": setting.config_value, "is_secret": setting.is_secret,
                  "updated_by": setting.updated_by, "updated_at": now},
        ).returning(M)
        row = (await self.s.execute(stmt)).scalar_one()
        return _entity(row)

    async def delete(self, category: str, key: str) -> bool:
        res = await self.s.execute(delete(M).where(M.tenant_id == self.t, M.category == category,
                                                   M.config_key == key))
        return res.rowcount > 0

    async def list(self, category: str | None = None) -> list[TenantSetting]:
        stmt = select(M).where(M.tenant_id == self.t)
        if category:
            stmt = stmt.where(M.category == category)
        rows = await self.s.scalars(stmt.order_by(M.category, M.config_key))
        return [_entity(r) for r in rows]


_AUDIT_FIELDS = ("tenant_id", "audit_id", "actor_id", "actor_email", "action", "category", "changes", "created_at",
                 "source_ip", "user_agent", "correlation_id")


class PostgresConfigAuditRepository(ConfigAuditRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    async def append(self, entry: ConfigAuditEntry) -> None:
        row = {f: getattr(entry, f) for f in _AUDIT_FIELDS}
        for key, value in request_context().items():
            row[key] = row[key] or value
        self.s.add(A(**row))
        await self.s.flush()

    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[ConfigAuditEntry], int]:
        stmt = select(A).where(A.tenant_id == self.t)
        if filters.get("category"):
            stmt = stmt.where(A.category == filters["category"])
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self.s.scalars(stmt.order_by(A.created_at.desc()).offset(offset).limit(limit))
        return [ConfigAuditEntry(**{f: getattr(r, f) for f in _AUDIT_FIELDS}) for r in rows], int(total or 0)
