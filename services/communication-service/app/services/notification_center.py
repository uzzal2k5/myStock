"""Notification bell: each person's in-app notifications, their read state and visibility."""

from __future__ import annotations

import uuid
from typing import Callable

from app.models.notification import Notification
from app.services.repositories.interfaces import CommunicationUnitOfWork


class NotificationCenter:
    def __init__(self, uow_factory: Callable[[uuid.UUID], CommunicationUnitOfWork]):
        self.uow_factory = uow_factory

    async def notify(self, tenant_id: uuid.UUID, user_ids: list[uuid.UUID], title: str, *, body: str | None = None,
                     category: str = "general", severity: str = "info", link: str | None = None) -> int:
        """Store one notification per recipient (duplicates in user_ids are ignored)."""
        recipients = list(dict.fromkeys(user_ids))
        if not recipients:
            return 0
        async with self.uow_factory(tenant_id) as uow:
            for user_id in recipients:
                await uow.notifications.add(Notification(tenant_id=tenant_id, user_id=user_id, title=title, body=body,
                                                         category=category, severity=severity, link=link))
        return len(recipients)

    async def list(self, tenant_id: uuid.UUID, user_id: uuid.UUID, offset: int, limit: int,
                   unread_only: bool = False) -> tuple[list[Notification], int, int]:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.notifications.list(user_id, offset, limit, unread_only)

    async def unread_count(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> int:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.notifications.unread_count(user_id)

    async def mark(self, tenant_id: uuid.UUID, user_id: uuid.UUID, ids: list[uuid.UUID] | None, read: bool) -> int:
        async with self.uow_factory(tenant_id) as uow:
            changed = await uow.notifications.set_read(user_id, ids, read)
            return changed

    async def dismiss(self, tenant_id: uuid.UUID, user_id: uuid.UUID, ids: list[uuid.UUID] | None,
                      read_only: bool = False) -> int:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.notifications.dismiss(user_id, ids, read_only)
