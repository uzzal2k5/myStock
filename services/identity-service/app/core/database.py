"""Database handle and tenant-bound unit of work."""

from __future__ import annotations

import uuid
from contextlib import AsyncExitStack

from tenant_db import Database

from app.services.repositories.interfaces import IdentityUnitOfWork
from app.services.repositories.postgres_identity_repositories import (
    PostgresAdminAuditRepository,
    PostgresRoleRepository,
    PostgresTenantRepository,
    PostgresUserRepository,
)


class SqlIdentityUnitOfWork(IdentityUnitOfWork):
    def __init__(self, db: Database, tenant_id: uuid.UUID | None):
        self.db = db
        self.tenant_id = tenant_id
        self._stack = AsyncExitStack()

    async def __aenter__(self) -> "SqlIdentityUnitOfWork":
        cm = self.db.tenant_session(self.tenant_id) if self.tenant_id else self.db.system_session()
        session = await self._stack.enter_async_context(cm)
        self.tenants = PostgresTenantRepository(session)
        if self.tenant_id:
            self.roles = PostgresRoleRepository(session, self.tenant_id)
            self.users = PostgresUserRepository(session, self.tenant_id)
            self.audit = PostgresAdminAuditRepository(session, self.tenant_id)
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._stack.__aexit__(*exc)


def uow_factory(db: Database):
    def _make(tenant_id: uuid.UUID | None) -> SqlIdentityUnitOfWork:
        return SqlIdentityUnitOfWork(db, tenant_id)

    return _make
