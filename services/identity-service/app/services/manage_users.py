"""Tenant user administration: local users, role assignment and the user's tenant role.

Rules for the tenant role (Tenant Administrator / Tenant User):

* Only a Tenant Administrator can make someone a Tenant Administrator or demote one, and only a
  Tenant Administrator can change any other detail of a Tenant Administrator's account. A Tenant
  User who has ``users:write`` can therefore manage Tenant Users only.
* Only a Tenant Administrator can add users. While Active Directory or LDAP sign-in is enabled,
  local (portal password) Tenant Users cannot be added: accounts come from the directory's group rules.
  Local Tenant Administrators can still be added, because they are the break-glass sign-in that keeps the
  tenant reachable when the directory is down.
* The tenant always keeps at least one active Tenant Administrator.
* Every change is written to the admin audit log in the same transaction.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from common_errors import BadRequestError, ConflictError, NotFoundError, PermissionDeniedError

from app.models.audit_entry import Actor, AdminAuditEntry
from app.models.auth_provider import AuthProvider
from app.models.password_policy import password_policy_violations
from app.models.role import TenantRole
from app.models.user import User
from app.services.password_hasher import PasswordHasher
from app.services.ports import IdentityEventPublisher
from app.services.repositories.interfaces import IdentityUnitOfWork
from app.services.session_service import SessionService

DIRECTORY_ACTIVE = ("Local users cannot be added while {name} sign-in is enabled: accounts are created from the "
                    "directory's group rules. Turn it off in Settings → Sign-in configuration to add local users.")
DIRECTORY_NAMES = {"ad": "Active Directory", "ldap": "LDAP"}


class ActiveSignInMethod(Protocol):
    async def active_method(self, tenant_id: uuid.UUID) -> str | None: ...


LAST_ADMIN = "The tenant must keep at least one active Tenant Administrator"
LAST_LOCAL_ADMIN = ("The tenant must keep at least one active Tenant Administrator who signs in with a portal "
                    "password, so it can never be locked out if AD, LDAP or SSO stops working")


@dataclass
class CreateUserCommand:
    email: str
    full_name: str | None
    auth_provider: str
    password: str | None
    role_id: uuid.UUID | None
    is_active: bool = True
    tenant_role: str = TenantRole.USER.value


@dataclass
class UpdateUserCommand:
    full_name: str | None = None
    is_active: bool | None = None
    role_id: uuid.UUID | None = None
    password: str | None = None
    tenant_role: str | None = None


def _audit(tenant_id: uuid.UUID, actor: Actor, action: str, user: User, details: dict[str, Any]) -> AdminAuditEntry:
    return AdminAuditEntry(tenant_id=tenant_id, action=action, target_type="user", target_id=str(user.user_id),
                           actor_id=actor.user_id, actor_email=actor.email,
                           details={"email": user.email, **details})


class UserAdministration:
    def __init__(self, uow_factory: Callable[[uuid.UUID], IdentityUnitOfWork], hasher: PasswordHasher,
                 sessions: SessionService, publisher: IdentityEventPublisher,
                 sign_in: ActiveSignInMethod | None = None):
        self.uow_factory = uow_factory
        self.sign_in = sign_in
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

    def _check_password(self, password: str) -> None:
        problems = password_policy_violations(password)
        if problems:
            raise BadRequestError("password must contain " + ", ".join(problems))

    async def create(self, tenant_id: uuid.UUID, cmd: CreateUserCommand, actor: Actor) -> User:
        provider = AuthProvider(cmd.auth_provider)
        tenant_role = TenantRole(cmd.tenant_role)
        if not actor.is_tenant_admin:
            raise PermissionDeniedError("Only a Tenant Administrator can add users")
        if provider is AuthProvider.LOCAL and tenant_role is not TenantRole.ADMIN and self.sign_in is not None:
            active = await self.sign_in.active_method(tenant_id)
            if active in DIRECTORY_NAMES:
                raise ConflictError(DIRECTORY_ACTIVE.format(name=DIRECTORY_NAMES[active]))
        password_hash = None
        if provider is AuthProvider.LOCAL:
            if not cmd.password:
                raise BadRequestError("password is required for local users")
            self._check_password(cmd.password)
            password_hash = await self.hasher.hash(cmd.password)
        elif cmd.password:
            raise BadRequestError("Federated (AD/LDAP/SSO) users authenticate externally; omit password")

        user = User(tenant_id=tenant_id, email=cmd.email, full_name=cmd.full_name, auth_provider=provider,
                    password_hash=password_hash, role_id=cmd.role_id, is_active=cmd.is_active,
                    tenant_role=tenant_role)
        async with self.uow_factory(tenant_id) as uow:
            if cmd.role_id and await uow.roles.get(cmd.role_id) is None:
                raise BadRequestError("role_id does not exist in this tenant")
            if await uow.users.get_by_email(user.email):
                raise ConflictError("A user with this email already exists")
            await uow.users.add(user)
            await uow.audit.append(_audit(tenant_id, actor, "user.created", user, {
                "auth_provider": provider.value, "tenant_role": tenant_role.value,
                "role_id": str(cmd.role_id) if cmd.role_id else None, "is_active": cmd.is_active}))
        return user

    async def update(self, tenant_id: uuid.UUID, user_id: uuid.UUID, cmd: UpdateUserCommand,
                     actor: Actor) -> User:
        new_tenant_role = TenantRole(cmd.tenant_role) if cmd.tenant_role is not None else None
        async with self.uow_factory(tenant_id) as uow:
            user = await uow.users.get(user_id)
            if user is None:
                raise NotFoundError("User not found")
            if not actor.is_tenant_admin and (user.is_tenant_admin or new_tenant_role is not None):
                raise PermissionDeniedError(
                    "Only a Tenant Administrator can change a Tenant Administrator or a user's tenant role")
            if cmd.role_id is not None and await uow.roles.get(cmd.role_id) is None:
                raise BadRequestError("role_id does not exist in this tenant")
            if user_id == actor.user_id and cmd.is_active is False:
                raise BadRequestError("You cannot deactivate your own account")
            loses_admin = user.is_tenant_admin and user.is_active and (
                cmd.is_active is False or (new_tenant_role is not None and new_tenant_role is not TenantRole.ADMIN))
            if loses_admin and await uow.users.count_active_admins() <= 1:
                raise BadRequestError(LAST_ADMIN)
            if (loses_admin and user.auth_provider is AuthProvider.LOCAL
                    and await uow.users.count_active_local_admins() <= 1):
                raise BadRequestError(LAST_LOCAL_ADMIN)

            changes: dict[str, Any] = {}
            revoke = user.access_differs(is_active=cmd.is_active, role_id=cmd.role_id, tenant_role=new_tenant_role)
            if cmd.full_name is not None and cmd.full_name != user.full_name:
                changes["full_name"] = {"from": user.full_name, "to": cmd.full_name}
                user.full_name = cmd.full_name
            if cmd.is_active is not None and cmd.is_active != user.is_active:
                changes["is_active"] = {"from": user.is_active, "to": cmd.is_active}
                user.is_active = cmd.is_active
            if cmd.role_id is not None and cmd.role_id != user.role_id:
                changes["role_id"] = {"from": str(user.role_id) if user.role_id else None, "to": str(cmd.role_id)}
                user.role_id = cmd.role_id
            if new_tenant_role is not None and new_tenant_role != user.tenant_role:
                changes["tenant_role"] = {"from": user.tenant_role.value, "to": new_tenant_role.value}
                user.tenant_role = new_tenant_role
            if cmd.password is not None:
                if user.auth_provider is not AuthProvider.LOCAL:
                    raise BadRequestError("Only local users have a platform password")
                self._check_password(cmd.password)
                user.password_hash = await self.hasher.hash(cmd.password)
                changes["password"] = "reset"  # never the value
                revoke = True
            await uow.users.update(user)
            if changes:
                action = "user.tenant_role_changed" if "tenant_role" in changes else "user.updated"
                await uow.audit.append(_audit(tenant_id, actor, action, user, {"changes": changes}))
        if revoke:
            await self.sessions.revoke_user_sessions(tenant_id, user_id)
            await self.publisher.user_access_changed(tenant_id, user_id)
        return user
