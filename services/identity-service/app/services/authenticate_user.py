"""Login (local / MS AD / OpenLDAP) and refresh-token rotation.

When a tenant has an external sign-in method enabled (AD, LDAP or SSO):

* regular users can no longer sign in with a portal password; they must use that method;
* local Tenant Administrators keep password sign-in as a break-glass account, so a broken or
  disabled directory never locks the tenant out;
* AD/LDAP sign-ins can be authorized by group: members of the allowed group may sign in, the
  admin group grants Tenant Administrator, and mapped groups set the role. Access is re-synced on
  every sign-in, and existing portal (local) accounts of regular users move to the directory.

Every failed sign-in with a known tenant is written to the admin audit log.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Callable

from common_errors import AppError, UnauthorizedError

from app.models.audit_entry import AdminAuditEntry
from app.models.auth_provider import AuthProvider
from app.models.role import TENANT_USER_ROLE, Role, TenantRole
from app.models.sign_in import METHOD_LABEL, GroupDecision, GroupPolicy, decide_access
from app.models.tenant import Tenant
from app.models.user import User
from app.services.password_hasher import PasswordHasher
from app.services.ports import DirectoryAuthenticator, DirectorySettingsReader
from app.services.repositories.interfaces import IdentityUnitOfWork
from app.services.session_service import SessionService, TokenPair
from app.services.tenant_lookup import resolve_tenant

logger = logging.getLogger(__name__)
INVALID_CREDENTIALS = "Invalid credentials"
UNKNOWN = "unknown"


@dataclass
class LoginResult:
    tokens: TokenPair
    user: User
    role: Role | None
    tenant: Tenant


async def record_failure(uow_factory: Callable[[uuid.UUID], IdentityUnitOfWork], tenant_id: uuid.UUID,
                         email: str, method: str, reason: str, client_ip: str | None = None) -> None:
    """Audit a failed sign-in. Never let audit trouble change the sign-in answer."""
    try:
        async with uow_factory(tenant_id) as uow:
            await uow.audit.append(AdminAuditEntry(
                tenant_id=tenant_id, action="auth.login_failed", target_type="auth", target_id=email[:255],
                actor_email=email[:255], details={"method": method, "reason": reason, "ip": client_ip}))
    except Exception:  # pragma: no cover - logged, not raised
        logger.exception("login_failure_audit_failed")


async def link_external_user(uow_factory: Callable[[uuid.UUID], IdentityUnitOfWork], sessions: SessionService,
                             tenant: Tenant, provider: AuthProvider, email: str, user: User | None,
                             decision: GroupDecision | None, jit: tuple[bool, uuid.UUID | None]) -> User | None:
    """Create, convert or re-sync the platform account of someone the directory/IdP accepted.

    Returns None when the person has no account and may not get one."""
    tid = tenant.tenant_id
    changes: dict = {}
    async with uow_factory(tid) as uow:
        if user is None:
            if decision is not None:
                role_id = decision.role_id
                if role_id is None and decision.tenant_role is TenantRole.USER:
                    fallback = await uow.roles.get_by_name(TENANT_USER_ROLE)
                    role_id = fallback.role_id if fallback else None
            else:
                enabled, role_id = jit
                if not enabled or role_id is None:
                    return None
            if role_id is not None and await uow.roles.get(role_id) is None:
                return None
            user = User(tenant_id=tid, email=email, auth_provider=provider, role_id=role_id,
                        tenant_role=decision.tenant_role if decision else TenantRole.USER)
            await uow.users.add(user)
            await uow.audit.append(AdminAuditEntry(
                tenant_id=tid, action="user.provisioned", target_type="user", target_id=str(user.user_id),
                actor_email=f"{provider.value}-sign-in", details={
                    "email": email, "tenant_role": user.tenant_role.value,
                    "role_id": str(role_id) if role_id else None,
                    "groups": list(decision.matched) if decision else []}))
            return user

        if user.auth_provider is not provider:
            # A regular portal account moves to the directory; the password stops working.
            changes["auth_provider"] = {"from": user.auth_provider.value, "to": provider.value}
            user.password_hash = None
            user.auth_provider = provider
        if decision is not None:
            if decision.tenant_role is not user.tenant_role:
                changes["tenant_role"] = {"from": user.tenant_role.value, "to": decision.tenant_role.value}
                user.tenant_role = decision.tenant_role
            if decision.role_id is not None and decision.role_id != user.role_id:
                if await uow.roles.get(decision.role_id) is not None:
                    changes["role_id"] = {"from": str(user.role_id) if user.role_id else None,
                                          "to": str(decision.role_id)}
                    user.role_id = decision.role_id
        if changes:
            await uow.users.update(user)
            await uow.audit.append(AdminAuditEntry(
                tenant_id=tid, action="user.synced_from_directory", target_type="user", target_id=str(user.user_id),
                actor_email=f"{provider.value}-sign-in",
                details={"email": email, "changes": changes, "groups": list(decision.matched) if decision else []}))
    if changes:
        await sessions.revoke_user_sessions(tid, user.user_id)  # older tokens carry the old access
    return user


class LoginUser:
    def __init__(self, uow_factory: Callable[[uuid.UUID], IdentityUnitOfWork], hasher: PasswordHasher,
                 sessions: SessionService, directory: DirectoryAuthenticator,
                 directory_settings: DirectorySettingsReader):
        self.uow_factory = uow_factory
        self.hasher = hasher
        self.sessions = sessions
        self.directory = directory
        self.directory_settings = directory_settings

    async def _active_method(self, tenant_id: uuid.UUID) -> str | None:
        try:
            return await self.directory_settings.active_method(tenant_id)
        except AppError:
            return UNKNOWN  # settings unreachable: fail closed for everyone but local admins

    async def execute(self, tenant_ref: str | uuid.UUID, email: str, password: str, provider: str,
                      client_ip: str | None = None) -> LoginResult:
        try:
            provider_enum = AuthProvider(provider)
        except ValueError as exc:
            raise UnauthorizedError(INVALID_CREDENTIALS) from exc
        if provider_enum is AuthProvider.SSO:
            raise UnauthorizedError("SSO users must sign in through /auth/sso/{provider}/authorize")
        email = email.strip().lower()

        tenant = await resolve_tenant(self.uow_factory, tenant_ref)
        if tenant is None or not tenant.is_active:
            raise UnauthorizedError(INVALID_CREDENTIALS)
        tenant_id = tenant.tenant_id

        async def fail(reason: str, message: str = INVALID_CREDENTIALS) -> UnauthorizedError:
            await record_failure(self.uow_factory, tenant_id, email, provider_enum.value, reason, client_ip)
            return UnauthorizedError(message)

        if not password:
            # An empty password would be an anonymous LDAP bind: always reject.
            raise await fail("empty_password")
        async with self.uow_factory(tenant_id) as uow:
            user = await uow.users.get_by_email(email)
        active = await self._active_method(tenant_id)

        if provider_enum is AuthProvider.LOCAL:
            valid = await self.hasher.verify(password, user.password_hash if user else None)
            if not valid or user is None or user.auth_provider is not AuthProvider.LOCAL:
                raise await fail("bad_credentials")
            if active and not user.is_tenant_admin:
                label = METHOD_LABEL.get(active, "your organisation's sign-in")
                raise await fail("local_sign_in_disabled", f"Your organisation signs in with {label}. "
                                 "Choose it on the sign-in page." if active != UNKNOWN else
                                 "Sign-in is temporarily unavailable. Try again shortly.")
        else:
            if active != provider_enum.value:
                raise await fail("method_not_enabled", f"{METHOD_LABEL[provider_enum.value]} sign-in is not "
                                 "enabled for your organisation")
            if user is not None and user.auth_provider is not provider_enum and not (
                    user.auth_provider is AuthProvider.LOCAL and not user.is_tenant_admin):
                raise await fail("provider_mismatch")
            ident = await self.directory.authenticate(tenant_id, provider_enum.value, email, password)
            if ident is None:
                raise await fail("bad_credentials")
            values = await self.directory_settings.method_settings(tenant_id, provider_enum.value)
            policy = GroupPolicy.from_settings(values)
            decision = None
            if policy.group_based:
                decision = decide_access(policy, ident.groups)
                if not decision.allowed:
                    raise await fail("not_in_allowed_group",
                                     "Your directory account is not in a group allowed to use myStock")
            jit = await self.directory_settings.jit_settings(tenant_id, provider_enum.value)
            user = await link_external_user(self.uow_factory, self.sessions, tenant, provider_enum, email, user,
                                            decision, jit)
            if user is None:
                raise await fail("no_account")

        if not user.is_active:
            raise await fail("account_disabled")
        return await self._issue(tenant, user)

    async def _issue(self, tenant: Tenant, user: User) -> LoginResult:
        async with self.uow_factory(tenant.tenant_id) as uow:
            role = await uow.roles.get(user.role_id) if user.role_id else None
        return LoginResult(await self.sessions.issue(user, role, tenant.slug), user, role, tenant)


class RefreshSession:
    def __init__(self, uow_factory: Callable[[uuid.UUID], IdentityUnitOfWork], sessions: SessionService,
                 directory_settings: DirectorySettingsReader | None = None):
        self.uow_factory = uow_factory
        self.sessions = sessions
        self.directory_settings = directory_settings

    async def _local_blocked(self, user: User) -> bool:
        """A regular user's portal-password session ends once an external method is enabled."""
        if self.directory_settings is None or user.is_tenant_admin or user.auth_provider is not AuthProvider.LOCAL:
            return False
        try:
            return await self.directory_settings.active_method(user.tenant_id) is not None
        except AppError:
            return True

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
        if await self._local_blocked(user):
            raise UnauthorizedError("Your organisation now signs in with its directory or SSO; sign in again")
        return LoginResult(await self.sessions.issue(user, role, tenant.slug), user, role, tenant)
