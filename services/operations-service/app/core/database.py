from __future__ import annotations

import uuid
from contextlib import AsyncExitStack

from tenant_db import Database

from app.services.repositories.interfaces import OperationsUnitOfWork
from app.services.repositories.postgres_operations_repositories import (
    PostgresMeetingRepository,
    PostgresTaskHistoryRepository,
    PostgresTaskRepository,
)


class SqlOperationsUnitOfWork(OperationsUnitOfWork):
    def __init__(self, db: Database, tenant_id: uuid.UUID):
        self.db, self.tenant_id = db, tenant_id
        self._stack = AsyncExitStack()

    async def __aenter__(self) -> "SqlOperationsUnitOfWork":
        s = await self._stack.enter_async_context(self.db.tenant_session(self.tenant_id))
        self.tasks = PostgresTaskRepository(s, self.tenant_id)
        self.history = PostgresTaskHistoryRepository(s, self.tenant_id)
        self.meetings = PostgresMeetingRepository(s, self.tenant_id)
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._stack.__aexit__(*exc)


def uow_factory(db: Database):
    return lambda tenant_id: SqlOperationsUnitOfWork(db, tenant_id)
