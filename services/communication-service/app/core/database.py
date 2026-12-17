from __future__ import annotations

import uuid
from contextlib import AsyncExitStack

from tenant_db import Database

from app.services.repositories.interfaces import CommunicationUnitOfWork
from app.services.repositories.postgres_email_repository import PostgresEmailRepository
from app.services.repositories.postgres_inquiry_repository import PostgresInquiryRepository
from app.services.repositories.postgres_notification_repository import PostgresNotificationRepository


class SqlCommunicationUnitOfWork(CommunicationUnitOfWork):
    def __init__(self, db: Database, tenant_id: uuid.UUID):
        self.db, self.tenant_id = db, tenant_id
        self._stack = AsyncExitStack()

    async def __aenter__(self) -> "SqlCommunicationUnitOfWork":
        s = await self._stack.enter_async_context(self.db.tenant_session(self.tenant_id))
        self.emails = PostgresEmailRepository(s, self.tenant_id)
        self.notifications = PostgresNotificationRepository(s, self.tenant_id)
        self.inquiries = PostgresInquiryRepository(s, self.tenant_id)
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._stack.__aexit__(*exc)


def uow_factory(db: Database):
    return lambda tenant_id: SqlCommunicationUnitOfWork(db, tenant_id)
