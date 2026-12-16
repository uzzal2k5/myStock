from __future__ import annotations

import dataclasses
import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ....domain.entities.email import EmailRecord
from ....domain.repositories.interfaces import EmailRepository
from ..models.email_models import EmailModel as M

_FIELDS = [f.name for f in dataclasses.fields(EmailRecord)]


def _entity(row: M) -> EmailRecord:
    return EmailRecord(**{f: getattr(row, f) for f in _FIELDS})


def _apply(row: M, e: EmailRecord) -> None:
    for f in _FIELDS:
        value = getattr(e, f)
        setattr(row, f, list(value) if isinstance(value, list) else value)


class PostgresEmailRepository(EmailRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    def _base(self):
        return select(M).where(M.tenant_id == self.t)

    async def add(self, email: EmailRecord) -> None:
        row = M()
        _apply(row, email)
        self.s.add(row)
        await self.s.flush()

    async def get(self, email_id: uuid.UUID) -> EmailRecord | None:
        row = await self.s.scalar(self._base().where(M.email_id == email_id))
        return _entity(row) if row else None

    async def update(self, email: EmailRecord) -> None:
        row = await self.s.scalar(self._base().where(M.email_id == email.email_id))
        _apply(row, email)
        await self.s.flush()

    async def get_by_message_ids(self, message_ids: list[str]) -> list[EmailRecord]:
        if not message_ids:
            return []
        rows = await self.s.scalars(self._base().where(M.message_id.in_(message_ids)))
        return [_entity(r) for r in rows]

    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[EmailRecord], int]:
        stmt = self._base()
        if q := filters.pop("q", None):
            like = f"%{q}%"
            stmt = stmt.where(or_(M.subject.ilike(like), M.sender.ilike(like), M.body_text.ilike(like)))
        for key, value in filters.items():
            stmt = stmt.where(getattr(M, key) == value)
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self.s.scalars(stmt.order_by(M.sent_received_at.desc()).offset(offset).limit(limit))
        return [_entity(r) for r in rows], int(total or 0)
