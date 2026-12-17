from __future__ import annotations

import uuid
from contextlib import AsyncExitStack

from tenant_db import Database

from app.services.repositories.interfaces import ProcurementUnitOfWork
from app.services.repositories.postgres_procurement_repository import (
    PostgresAuditRepository,
    PostgresRequisitionRepository,
)


class SqlProcurementUnitOfWork(ProcurementUnitOfWork):
    def __init__(self, db: Database, tenant_id: uuid.UUID):
        self.db, self.tenant_id = db, tenant_id
        self._stack = AsyncExitStack()

    async def __aenter__(self) -> "SqlProcurementUnitOfWork":
        s = await self._stack.enter_async_context(self.db.tenant_session(self.tenant_id))
        self.requisitions = PostgresRequisitionRepository(s, self.tenant_id)
        self.audit = PostgresAuditRepository(s, self.tenant_id)
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._stack.__aexit__(*exc)


def uow_factory(db: Database):
    return lambda tenant_id: SqlProcurementUnitOfWork(db, tenant_id)
