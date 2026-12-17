"""Dependency-injection wiring: builds use cases from the app container."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from redis.asyncio import Redis
from tenant_auth import TokenService
from tenant_db import Database

from app.services.password_hasher import PasswordHasher
from app.services.ports import DirectoryAuthenticator, DomainTxtResolver, IdentityEventPublisher, OidcClient
from app.services.session_service import SessionService
from app.services.authenticate_user import LoginUser, RefreshSession
from app.services.directory_lookup import DirectoryLookup
from app.services.manage_roles import RoleAdministration
from app.services.manage_tenant import TenantAdministration
from app.services.tenant_domain import TenantDomainAdministration
from app.services.sign_in_config import SettingsWriter, SignInConfiguration
from app.services.manage_users import UserAdministration
from app.services.onboard_tenant import OnboardTenant
from app.services.sso_login import CompleteSsoLogin, StartSsoLogin
from app.services.clients.settings_reader import IdentitySettingsReader
from app.core.database import uow_factory


@dataclass
class Container:
    db: Database
    redis: Redis
    tokens: TokenService
    sessions: SessionService
    hasher: PasswordHasher
    publisher: IdentityEventPublisher
    directory: DirectoryAuthenticator
    oidc: OidcClient
    settings_reader: IdentitySettingsReader
    settings_writer: SettingsWriter
    dns: DomainTxtResolver


def container(request: Request) -> Container:
    return request.app.state.container


def onboard_tenant_uc(request: Request) -> OnboardTenant:
    c = container(request)
    return OnboardTenant(uow_factory(c.db), c.hasher, c.publisher)


def login_uc(request: Request) -> LoginUser:
    c = container(request)
    return LoginUser(uow_factory(c.db), c.hasher, c.sessions, c.directory, c.settings_reader)


def refresh_uc(request: Request) -> RefreshSession:
    c = container(request)
    return RefreshSession(uow_factory(c.db), c.sessions, c.settings_reader)


def sso_start_uc(request: Request) -> StartSsoLogin:
    c = container(request)
    return StartSsoLogin(uow_factory(c.db), c.oidc, c.sessions)


def sso_complete_uc(request: Request) -> CompleteSsoLogin:
    c = container(request)
    return CompleteSsoLogin(uow_factory(c.db), c.oidc, c.sessions, c.settings_reader)


def users_uc(request: Request) -> UserAdministration:
    c = container(request)
    return UserAdministration(uow_factory(c.db), c.hasher, c.sessions, c.publisher, c.settings_reader)


def roles_uc(request: Request) -> RoleAdministration:
    c = container(request)
    return RoleAdministration(uow_factory(c.db), c.sessions)


def lookup_uc(request: Request) -> DirectoryLookup:
    return DirectoryLookup(uow_factory(container(request).db))


def tenant_admin_uc(request: Request) -> TenantAdministration:
    return TenantAdministration(uow_factory(container(request).db))


def tenant_domain_uc(request: Request) -> TenantDomainAdministration:
    c = container(request)
    return TenantDomainAdministration(uow_factory(c.db), c.dns)


def sign_in_config_uc(request: Request) -> SignInConfiguration:
    c = container(request)
    return SignInConfiguration(uow_factory(c.db), c.settings_reader, c.settings_writer, c.directory, c.oidc)


def settings_reader_dep(request: Request) -> IdentitySettingsReader:
    return container(request).settings_reader
