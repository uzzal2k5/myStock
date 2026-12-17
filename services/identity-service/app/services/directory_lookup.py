"""Internal lookups used by other services over the internal API."""

from __future__ import annotations

import uuid
from typing import Callable

from common_errors import NotFoundError

from app.models.tenant import Tenant
from app.models.user import User
from app.services.repositories.interfaces import IdentityUnitOfWork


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

    async def profile(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> tuple[User, str | None, Tenant]:
        """The signed-in user's own profile: the user, their role's name and their tenant."""
        async with self.uow_factory(tenant_id) as uow:
            user = await uow.users.get(user_id)
            tenant = await uow.tenants.get(tenant_id)
            role = await uow.roles.get(user.role_id) if user and user.role_id else None
        if user is None or tenant is None:
            raise NotFoundError("User not found")
        return user, role.name if role else None, tenant

    async def active_users(self, tenant_id: uuid.UUID, q: str | None, limit: int) -> list[User]:
        """Active people in the tenant, for pickers in other services (e.g. PR/PO "raised by")."""
        async with self.uow_factory(tenant_id) as uow:
            users, _ = await uow.users.list(0, limit, {"q": q, "is_active": True})
        return users
