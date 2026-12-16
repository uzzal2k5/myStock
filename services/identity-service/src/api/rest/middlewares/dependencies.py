"""Dependency-injection wiring: builds use cases from the app container."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from redis.asyncio import Redis
from tenant_auth import TokenService
from tenant_db import Database

from ....application.services.password_hasher import PasswordHasher
from ....application.services.ports import DirectoryAuthenticator, IdentityEventPublisher, OidcClient
from ....application.services.session_service import SessionService
from ....application.use_cases.authenticate_user import LoginUser, RefreshSession
from ....application.use_cases.directory_lookup import DirectoryLookup
from ....application.use_cases.manage_roles import RoleAdministration
from ....application.use_cases.manage_users import UserAdministration
from ....application.use_cases.onboard_tenant import OnboardTenant
from ....application.use_cases.sso_login import CompleteSsoLogin, StartSsoLogin
from ....infrastructure.clients.settings_reader import IdentitySettingsReader
from ....infrastructure.database.db_connection import uow_factory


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
    return RefreshSession(uow_factory(c.db), c.sessions)


def sso_start_uc(request: Request) -> StartSsoLogin:
    c = container(request)
    return StartSsoLogin(c.oidc, c.sessions)


def sso_complete_uc(request: Request) -> CompleteSsoLogin:
    c = container(request)
    return CompleteSsoLogin(uow_factory(c.db), c.oidc, c.sessions, c.settings_reader)


def users_uc(request: Request) -> UserAdministration:
    c = container(request)
    return UserAdministration(uow_factory(c.db), c.hasher, c.sessions, c.publisher)


def roles_uc(request: Request) -> RoleAdministration:
    c = container(request)
    return RoleAdministration(uow_factory(c.db), c.sessions)


def lookup_uc(request: Request) -> DirectoryLookup:
    return DirectoryLookup(uow_factory(container(request).db))
