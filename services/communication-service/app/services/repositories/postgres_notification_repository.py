from __future__ import annotations

import dataclasses
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, update

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db.email_models import NotificationModel as M
from app.models.notification import Notification
from app.services.repositories.interfaces import NotificationRepository

_FIELDS = [f.name for f in dataclasses.fields(Notification)]


def _entity(row: M) -> Notification:
    return Notification(**{f: getattr(row, f) for f in _FIELDS})


class PostgresNotificationRepository(NotificationRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    def _visible(self, user_id: uuid.UUID):
        return (M.tenant_id == self.t, M.user_id == user_id, M.dismissed_at.is_(None))

    async def add(self, n: Notification) -> None:
        self.s.add(M(**{f: getattr(n, f) for f in _FIELDS}))
        await self.s.flush()

    async def list(self, user_id: uuid.UUID, offset: int, limit: int,
                   unread_only: bool) -> tuple[list[Notification], int, int]:
        where = list(self._visible(user_id))
        unread = await self.s.scalar(select(func.count()).select_from(M).where(*where, M.is_read.is_(False)))
        if unread_only:
            where.append(M.is_read.is_(False))
        total = await self.s.scalar(select(func.count()).select_from(M).where(*where))
        rows = await self.s.scalars(select(M).where(*where).order_by(M.created_at.desc(), M.notification_id)
                                    .offset(offset).limit(limit))
        return [_entity(r) for r in rows], int(total or 0), int(unread or 0)

    async def unread_count(self, user_id: uuid.UUID) -> int:
        return int(await self.s.scalar(select(func.count()).select_from(M).where(
            *self._visible(user_id), M.is_read.is_(False))) or 0)

    async def set_read(self, user_id: uuid.UUID, ids: list[uuid.UUID] | None, read: bool) -> int:
        """Mark the user's notifications (all visible ones when ids is None) read or unread."""
        stmt = update(M).where(*self._visible(user_id), M.is_read.is_(not read))
        if ids is not None:
            stmt = stmt.where(M.notification_id.in_(ids))
        now = datetime.now(timezone.utc) if read else None
        result = await self.s.execute(stmt.values(is_read=read, read_at=now))
        return result.rowcount or 0

    async def dismiss(self, user_id: uuid.UUID, ids: list[uuid.UUID] | None, read_only: bool = False) -> int:
        """Hide notifications from the bell (kept for the record, never shown again)."""
        stmt = update(M).where(*self._visible(user_id))
        if ids is not None:
            stmt = stmt.where(M.notification_id.in_(ids))
        if read_only:
            stmt = stmt.where(M.is_read.is_(True))
        result = await self.s.execute(stmt.values(dismissed_at=datetime.now(timezone.utc)))
        return result.rowcount or 0
