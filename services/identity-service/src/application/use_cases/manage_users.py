"""Tenant user administration (local users + role assignment for federated users)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Callable

from common_errors import BadRequestError, ConflictError, NotFoundError

from ...domain.entities.user import User
from ...domain.repositories.interfaces import IdentityUnitOfWork
from ...domain.value_objects.auth_provider import AuthProvider
from ...domain.value_objects.password_policy import password_policy_violations
from ..services.password_hasher import PasswordHasher
from ..services.ports import IdentityEventPublisher
from ..services.session_service import SessionService


@dataclass
class CreateUserCommand:
    email: str
    full_name: str | None
    auth_provider: str
    password: str | None
    role_id: uuid.UUID | None
    is_active: bool = True


@dataclass
class UpdateUserCommand:
    full_name: str | None = None
    is_active: bool | None = None
    role_id: uuid.UUID | None = None
    password: str | None = None


class UserAdministration:
    def __init__(self, uow_factory: Callable[[uuid.UUID], IdentityUnitOfWork], hasher: PasswordHasher,
                 sessions: SessionService, publisher: IdentityEventPublisher):
        self.uow_factory = uow_factory
        self.hasher = hasher
        self.sessions = sessions
        self.publisher = publisher

    async def list(self, tenant_id: uuid.UUID, offset: int, limit: int,
                   filters: dict[str, Any]) -> tuple[list[User], int]:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.users.list(offset, limit, filters)

    async def get(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> User:
        async with self.uow_factory(tenant_id) as uow:
            user = await uow.users.get(user_id)
        if user is None:
            raise NotFoundError("User not found")
        return user

    async def create(self, tenant_id: uuid.UUID, cmd: CreateUserCommand) -> User:
        provider = AuthProvider(cmd.auth_provider)
        password_hash = None
        if provider is AuthProvider.LOCAL:
            if not cmd.password:
                raise BadRequestError("password is required for local users")
            problems = password_policy_violations(cmd.password)
            if problems:
                raise BadRequestError("password must contain " + ", ".join(problems))
            password_hash = await self.hasher.hash(cmd.password)
        elif cmd.password:
            raise BadRequestError("Federated (AD/LDAP/SSO) users authenticate externally; omit password")

        user = User(tenant_id=tenant_id, email=cmd.email, full_name=cmd.full_name, auth_provider=provider,
                    password_hash=password_hash, role_id=cmd.role_id, is_active=cmd.is_active)
        async with self.uow_factory(tenant_id) as uow:
            if cmd.role_id and await uow.roles.get(cmd.role_id) is None:
                raise BadRequestError("role_id does not exist in this tenant")
            if await uow.users.get_by_email(user.email):
                raise ConflictError("A user with this email already exists")
            await uow.users.add(user)
        return user

    async def update(self, tenant_id: uuid.UUID, user_id: uuid.UUID, cmd: UpdateUserCommand,
                     actor_id: uuid.UUID) -> User:
        async with self.uow_factory(tenant_id) as uow:
            user = await uow.users.get(user_id)
            if user is None:
                raise NotFoundError("User not found")
            if cmd.role_id is not None and await uow.roles.get(cmd.role_id) is None:
                raise BadRequestError("role_id does not exist in this tenant")
            if user_id == actor_id and cmd.is_active is False:
                raise BadRequestError("You cannot deactivate your own account")
            revoke = user.access_differs(is_active=cmd.is_active, role_id=cmd.role_id)
            if cmd.full_name is not None:
                user.full_name = cmd.full_name
            if cmd.is_active is not None:
                user.is_active = cmd.is_active
            if cmd.role_id is not None:
                user.role_id = cmd.role_id
            if cmd.password is not None:
                if user.auth_provider is not AuthProvider.LOCAL:
                    raise BadRequestError("Only local users have a platform password")
                problems = password_policy_violations(cmd.password)
                if problems:
                    raise BadRequestError("password must contain " + ", ".join(problems))
                user.password_hash = await self.hasher.hash(cmd.password)
                revoke = True
            await uow.users.update(user)
        if revoke:
            await self.sessions.revoke_user_sessions(tenant_id, user_id)
            await self.publisher.user_access_changed(tenant_id, user_id)
        return user
