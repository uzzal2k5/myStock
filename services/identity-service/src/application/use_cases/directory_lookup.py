"""Internal lookups used by other services over the internal API."""

from __future__ import annotations

import uuid
from typing import Callable

from common_errors import NotFoundError

from ...domain.entities.tenant import Tenant
from ...domain.entities.user import User
from ...domain.repositories.interfaces import IdentityUnitOfWork


class DirectoryLookup:
    def __init__(self, uow_factory: Callable[[uuid.UUID | None], IdentityUnitOfWork]):
        self.uow_factory = uow_factory

    async def active_tenants(self) -> list[Tenant]:
        async with self.uow_factory(None) as uow:
            return await uow.tenants.list_by_status("active")

    async def user(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> User:
        async with self.uow_factory(tenant_id) as uow:
            user = await uow.users.get(user_id)
        if user is None:
            raise NotFoundError("User not found")
        return user
