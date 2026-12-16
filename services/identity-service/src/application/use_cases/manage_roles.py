"""Custom RBAC roles per tenant."""

from __future__ import annotations

import uuid
from typing import Callable

from common_errors import BadRequestError, ConflictError, NotFoundError

from ...domain.entities.role import Role
from ...domain.repositories.interfaces import IdentityUnitOfWork
from ...domain.value_objects.permission_matrix import PermissionMatrix
from ..services.session_service import SessionService


class RoleAdministration:
    def __init__(self, uow_factory: Callable[[uuid.UUID], IdentityUnitOfWork], sessions: SessionService):
        self.uow_factory = uow_factory
        self.sessions = sessions

    @staticmethod
    def _matrix(permissions: dict[str, list[str]]) -> PermissionMatrix:
        try:
            return PermissionMatrix.from_mapping(permissions)
        except ValueError as exc:
            raise BadRequestError(str(exc)) from exc

    async def list(self, tenant_id: uuid.UUID, offset: int, limit: int) -> tuple[list[Role], int]:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.roles.list(offset, limit)

    async def create(self, tenant_id: uuid.UUID, name: str, permissions: dict[str, list[str]]) -> Role:
        role = Role(tenant_id=tenant_id, name=name.strip(), permissions=self._matrix(permissions))
        async with self.uow_factory(tenant_id) as uow:
            if await uow.roles.get_by_name(role.name):
                raise ConflictError(f"Role '{role.name}' already exists")
            await uow.roles.add(role)
        return role

    async def update(self, tenant_id: uuid.UUID, role_id: uuid.UUID, name: str | None,
                     permissions: dict[str, list[str]] | None) -> Role:
        async with self.uow_factory(tenant_id) as uow:
            role = await uow.roles.get(role_id)
            if role is None:
                raise NotFoundError("Role not found")
            if role.is_system:
                raise BadRequestError("Built-in roles cannot be modified")
            if name:
                role.name = name.strip()
            if permissions is not None:
                role.permissions = self._matrix(permissions)
            await uow.roles.update(role)
            affected = await uow.users.ids_with_role(role_id)
        for user_id in affected:  # permission change => re-login required
            await self.sessions.revoke_user_sessions(tenant_id, user_id)
        return role
