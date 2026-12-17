"""OIDC single sign-on: authorization redirect (PKCE) and callback code exchange."""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from typing import Callable

from common_errors import NotImplementedFeatureError, UnauthorizedError

from app.services.repositories.interfaces import IdentityUnitOfWork
from app.models.auth_provider import AuthProvider
from app.services.ports import DirectorySettingsReader, OidcClient
from app.services.session_service import SessionService
from app.services.authenticate_user import LoginResult, link_external_user, record_failure
from app.services.tenant_lookup import resolve_tenant

SAML_PROVIDERS = {"saml"}


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class StartSsoLogin:
    def __init__(self, uow_factory: Callable[[uuid.UUID | None], IdentityUnitOfWork], oidc: OidcClient,
                 sessions: SessionService):
        self.uow_factory = uow_factory
        self.oidc = oidc
        self.sessions = sessions

    async def execute(self, tenant_ref: str | uuid.UUID, provider: str) -> str:
        if provider in SAML_PROVIDERS:
            raise NotImplementedFeatureError("SAML 2.0 is not available yet; configure an OIDC provider")
        tenant = await resolve_tenant(self.uow_factory, tenant_ref)
        if tenant is None or not tenant.is_active:
            raise UnauthorizedError("Unknown tenant")
        tenant_id = tenant.tenant_id
        state = secrets.token_urlsafe(32)
        verifier, challenge = _pkce_pair()
        url = await self.oidc.authorization_url(tenant_id, provider, state, challenge)
        await self.sessions.store_sso_state(
            state, {"tenant_id": str(tenant_id), "provider": provider, "code_verifier": verifier}
        )
        return url


class CompleteSsoLogin:
    def __init__(self, uow_factory: Callable[[uuid.UUID], IdentityUnitOfWork], oidc: OidcClient,
                 sessions: SessionService, directory_settings: DirectorySettingsReader):
        self.uow_factory = uow_factory
        self.oidc = oidc
        self.sessions = sessions
        self.directory_settings = directory_settings

    async def execute(self, provider: str, code: str, state: str) -> LoginResult:
        saved = await self.sessions.pop_sso_state(state)
        if saved is None or saved.get("provider") != provider:
            raise UnauthorizedError("Invalid or expired SSO state")
        tenant_id = uuid.UUID(saved["tenant_id"])
        email = (await self.oidc.fetch_user_email(tenant_id, provider, code, saved["code_verifier"])).lower()

        async with self.uow_factory(tenant_id) as uow:
            tenant = await uow.tenants.get(tenant_id)
            user = await uow.users.get_by_email(email)
        if tenant is None or not tenant.is_active:
            raise UnauthorizedError("Tenant is not active")
        if user is not None and user.auth_provider is not AuthProvider.SSO and (
                user.auth_provider is not AuthProvider.LOCAL or user.is_tenant_admin):
            # Directory accounts and local break-glass administrators are not taken over by SSO.
            await record_failure(self.uow_factory, tenant_id, email, "sso", "provider_mismatch")
            raise UnauthorizedError("No active SSO account is linked to this identity")
        jit = await self.directory_settings.jit_settings(tenant_id, "sso")
        user = await link_external_user(self.uow_factory, self.sessions, tenant, AuthProvider.SSO, email, user,
                                        None, jit)
        if user is None:
            await record_failure(self.uow_factory, tenant_id, email, "sso", "no_account")
            raise UnauthorizedError("No platform account is linked to this SSO identity")
        if not user.is_active:
            await record_failure(self.uow_factory, tenant_id, email, "sso", "account_disabled")
            raise UnauthorizedError("No active SSO account is linked to this identity")

        async with self.uow_factory(tenant_id) as uow:
            role = await uow.roles.get(user.role_id) if user.role_id else None
        return LoginResult(await self.sessions.issue(user, role, tenant.slug), user, role, tenant)
