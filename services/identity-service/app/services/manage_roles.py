"""Custom RBAC roles per tenant."""

from __future__ import annotations

import uuid
from typing import Callable

from common_errors import BadRequestError, ConflictError, NotFoundError

from app.models.audit_entry import Actor, AdminAuditEntry
from app.models.role import Role
from app.services.repositories.interfaces import IdentityUnitOfWork
from app.models.permission_matrix import PermissionMatrix
from app.services.session_service import SessionService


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

    @staticmethod
    def _audit(tenant_id: uuid.UUID, actor: Actor, action: str, role: Role, details: dict) -> AdminAuditEntry:
        return AdminAuditEntry(tenant_id=tenant_id, action=action, target_type="role", target_id=str(role.role_id),
                               actor_id=actor.user_id, actor_email=actor.email,
                               details={"name": role.name, **details})

    async def create(self, tenant_id: uuid.UUID, name: str, permissions: dict[str, list[str]],
                     actor: Actor) -> Role:
        role = Role(tenant_id=tenant_id, name=name.strip(), permissions=self._matrix(permissions))
        async with self.uow_factory(tenant_id) as uow:
            if await uow.roles.get_by_name(role.name):
                raise ConflictError(f"Role '{role.name}' already exists")
            await uow.roles.add(role)
            await uow.audit.append(self._audit(tenant_id, actor, "role.created", role,
                                               {"permissions": role.permissions.as_dict()}))
        return role

    async def update(self, tenant_id: uuid.UUID, role_id: uuid.UUID, name: str | None,
                     permissions: dict[str, list[str]] | None, actor: Actor) -> Role:
        async with self.uow_factory(tenant_id) as uow:
            role = await uow.roles.get(role_id)
            if role is None:
                raise NotFoundError("Role not found")
            if role.is_system:
                raise BadRequestError("Built-in roles cannot be modified")
            changes: dict = {}
            if name and name.strip() != role.name:
                changes["name"] = {"from": role.name, "to": name.strip()}
                role.name = name.strip()
            if permissions is not None:
                matrix = self._matrix(permissions)
                if matrix != role.permissions:
                    changes["permissions"] = {"from": role.permissions.as_dict(), "to": matrix.as_dict()}
                role.permissions = matrix
            await uow.roles.update(role)
            if changes:
                await uow.audit.append(self._audit(tenant_id, actor, "role.updated", role, {"changes": changes}))
            affected = await uow.users.ids_with_role(role_id)
        for user_id in affected:  # permission change => re-login required
            await self.sessions.revoke_user_sessions(tenant_id, user_id)
        return role
