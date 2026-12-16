from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ....domain.entities.tenant_setting import TenantSetting
from ....domain.repositories.interfaces import SettingsRepository
from ..models.settings_models import TenantSettingModel as M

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
