"""Login (local / MS AD / OpenLDAP) and refresh-token rotation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Callable

from common_errors import UnauthorizedError

from app.models.role import Role
from app.models.tenant import Tenant
from app.models.user import User
from app.services.repositories.interfaces import IdentityUnitOfWork
from app.models.auth_provider import AuthProvider
from app.services.password_hasher import PasswordHasher
from app.services.ports import DirectoryAuthenticator, DirectorySettingsReader
from app.services.session_service import SessionService, TokenPair
from app.services.tenant_lookup import resolve_tenant

INVALID_CREDENTIALS = "Invalid credentials"


@dataclass
class LoginResult:
    tokens: TokenPair
    user: User
    role: Role | None
    tenant: Tenant


class LoginUser:
    def __init__(self, uow_factory: Callable[[uuid.UUID], IdentityUnitOfWork], hasher: PasswordHasher,
                 sessions: SessionService, directory: DirectoryAuthenticator,
                 directory_settings: DirectorySettingsReader):
        self.uow_factory = uow_factory
        self.hasher = hasher
        self.sessions = sessions
        self.directory = directory
        self.directory_settings = directory_settings

    async def execute(self, tenant_ref: str | uuid.UUID, email: str, password: str, provider: str) -> LoginResult:
        try:
            provider_enum = AuthProvider(provider)
        except ValueError as exc:
            raise UnauthorizedError(INVALID_CREDENTIALS) from exc
        if provider_enum is AuthProvider.SSO:
            raise UnauthorizedError("SSO users must sign in through /auth/sso/{provider}/authorize")
        if not password:
            # An empty password would be an anonymous LDAP bind: always reject.
            raise UnauthorizedError(INVALID_CREDENTIALS)
        email = email.strip().lower()

        tenant = await resolve_tenant(self.uow_factory, tenant_ref)
        if tenant is None or not tenant.is_active:
            raise UnauthorizedError(INVALID_CREDENTIALS)
        tenant_id = tenant.tenant_id
        async with self.uow_factory(tenant_id) as uow:
            user = await uow.users.get_by_email(email)

        if provider_enum is AuthProvider.LOCAL:
            valid = await self.hasher.verify(password, user.password_hash if user else None)
            if not valid or user is None or user.auth_provider is not AuthProvider.LOCAL:
                raise UnauthorizedError(INVALID_CREDENTIALS)
        else:
            if user is not None and user.auth_provider is not provider_enum:
                raise UnauthorizedError(INVALID_CREDENTIALS)
            if not await self.directory.authenticate(tenant_id, provider_enum.value, email, password):
                raise UnauthorizedError(INVALID_CREDENTIALS)
            if user is None:
                user = await self._just_in_time_provision(tenant_id, provider_enum, email)

        if not user.is_active:
            raise UnauthorizedError(INVALID_CREDENTIALS)
        return await self._issue(tenant, user)

    async def _just_in_time_provision(self, tenant_id: uuid.UUID, provider: AuthProvider, email: str) -> User:
        enabled, default_role_id = await self.directory_settings.jit_settings(tenant_id, provider.value)
        if not enabled or default_role_id is None:
            raise UnauthorizedError(INVALID_CREDENTIALS)
        user = User(tenant_id=tenant_id, email=email, auth_provider=provider, role_id=default_role_id)
        async with self.uow_factory(tenant_id) as uow:
            if await uow.roles.get(default_role_id) is None:
                raise UnauthorizedError(INVALID_CREDENTIALS)
            await uow.users.add(user)
        return user

    async def _issue(self, tenant: Tenant, user: User) -> LoginResult:
        async with self.uow_factory(tenant.tenant_id) as uow:
            role = await uow.roles.get(user.role_id) if user.role_id else None
        return LoginResult(await self.sessions.issue(user, role, tenant.slug), user, role, tenant)


class RefreshSession:
    def __init__(self, uow_factory: Callable[[uuid.UUID], IdentityUnitOfWork], sessions: SessionService):
        self.uow_factory = uow_factory
        self.sessions = sessions

    async def execute(self, refresh_token: str) -> LoginResult:
        found = await self.sessions.consume_refresh_token(refresh_token)
        if found is None:
            raise UnauthorizedError("Invalid or expired refresh token")
        tenant_id, user_id = found
        async with self.uow_factory(tenant_id) as uow:
            tenant = await uow.tenants.get(tenant_id)
            user = await uow.users.get(user_id)
            role = await uow.roles.get(user.role_id) if user and user.role_id else None
        if tenant is None or not tenant.is_active or user is None or not user.is_active:
            raise UnauthorizedError("Invalid or expired refresh token")
        return LoginResult(await self.sessions.issue(user, role, tenant.slug), user, role, tenant)
