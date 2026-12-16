"""HTTP handlers: translate DTOs <-> use cases. No SQL or business rules here."""

from __future__ import annotations

import math
import uuid

from fastapi import Depends, Header, Query
from fastapi.responses import RedirectResponse
from tenant_auth import AuthContext, get_auth_context, internal_tenant_id
from tenant_db import PageParams

from ....application.use_cases.authenticate_user import LoginResult, LoginUser, RefreshSession
from ....application.use_cases.directory_lookup import DirectoryLookup
from ....application.use_cases.manage_roles import RoleAdministration
from ....application.use_cases.manage_users import CreateUserCommand, UpdateUserCommand, UserAdministration
from ....application.use_cases.onboard_tenant import OnboardTenant, OnboardTenantCommand
from ....application.use_cases.sso_login import CompleteSsoLogin, StartSsoLogin
from ....domain.entities.role import Role
from ....domain.entities.user import User
from ..dtos.identity_dtos import (
    InternalTenant,
    InternalUser,
    LoginRequest,
    LoginUser as LoginUserDto,
    RefreshRequest,
    RoleCreateRequest,
    RolePage,
    RoleResponse,
    RoleUpdateRequest,
    SsoCallbackRequest,
    TenantCreateRequest,
    TenantResponse,
    TokenResponse,
    UserCreateRequest,
    UserPage,
    UserResponse,
    UserUpdateRequest,
)
from ..middlewares.dependencies import (
    login_uc,
    lookup_uc,
    onboard_tenant_uc,
    refresh_uc,
    roles_uc,
    sso_complete_uc,
    sso_start_uc,
    users_uc,
)


def _user_dto(u: User) -> UserResponse:
    return UserResponse(user_id=u.user_id, tenant_id=u.tenant_id, email=u.email, full_name=u.full_name,
                        auth_provider=u.auth_provider.value, role_id=u.role_id, is_active=u.is_active,
                        created_at=u.created_at)


def _role_dto(r: Role) -> RoleResponse:
    return RoleResponse(role_id=r.role_id, tenant_id=r.tenant_id, name=r.name,
                        permissions=r.permissions.as_dict(), is_system=r.is_system)


def _token_dto(result: LoginResult) -> TokenResponse:
    t = result.tokens
    return TokenResponse(
        access_token=t.access_token, refresh_token=t.refresh_token, token_type=t.token_type,
        expires_in=t.expires_in,
        user=LoginUserDto(user_id=result.user.user_id, tenant_id=result.user.tenant_id, email=result.user.email,
                          role=result.role.name if result.role else None),
    )


def _pages(total: int, limit: int) -> int:
    return math.ceil(total / limit) if total else 0


# ---- tenants -----------------------------------------------------------------------------------
async def onboard_tenant(body: TenantCreateRequest, uc: OnboardTenant = Depends(onboard_tenant_uc)) -> TenantResponse:
    r = await uc.execute(OnboardTenantCommand(**body.model_dump()))
    return TenantResponse(**r.__dict__)


# ---- authentication ----------------------------------------------------------------------------
async def login(body: LoginRequest, x_tenant_id: uuid.UUID = Header(..., alias="X-Tenant-ID"),
                uc: LoginUser = Depends(login_uc)) -> TokenResponse:
    return _token_dto(await uc.execute(x_tenant_id, body.email, body.password, body.provider))


async def refresh(body: RefreshRequest, uc: RefreshSession = Depends(refresh_uc)) -> TokenResponse:
    return _token_dto(await uc.execute(body.refresh_token))


async def sso_authorize(provider: str, tenant_id: uuid.UUID = Query(...),
                        uc: StartSsoLogin = Depends(sso_start_uc)) -> RedirectResponse:
    return RedirectResponse(await uc.execute(tenant_id, provider), status_code=307)


async def sso_callback(provider: str, body: SsoCallbackRequest,
                       uc: CompleteSsoLogin = Depends(sso_complete_uc)) -> TokenResponse:
    return _token_dto(await uc.execute(provider, body.code, body.state))


# ---- users -------------------------------------------------------------------------------------
async def list_users(q: str | None = Query(None, max_length=100), is_active: bool | None = None,
                     auth_provider: str | None = Query(None, pattern="^(local|ad|ldap|sso)$"),
                     page: PageParams = Depends(), ctx: AuthContext = Depends(get_auth_context),
                     uc: UserAdministration = Depends(users_uc)) -> UserPage:
    users, total = await uc.list(ctx.tenant_id, page.offset, page.limit,
                                 {"q": q, "is_active": is_active, "auth_provider": auth_provider})
    return UserPage(items=[_user_dto(u) for u in users], total=total, page=page.page, limit=page.limit,
                    pages=_pages(total, page.limit))


async def get_user(user_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                   uc: UserAdministration = Depends(users_uc)) -> UserResponse:
    return _user_dto(await uc.get(ctx.tenant_id, user_id))


async def create_user(body: UserCreateRequest, ctx: AuthContext = Depends(get_auth_context),
                      uc: UserAdministration = Depends(users_uc)) -> UserResponse:
    return _user_dto(await uc.create(ctx.tenant_id, CreateUserCommand(**body.model_dump())))


async def update_user(user_id: uuid.UUID, body: UserUpdateRequest, ctx: AuthContext = Depends(get_auth_context),
                      uc: UserAdministration = Depends(users_uc)) -> UserResponse:
    cmd = UpdateUserCommand(**body.model_dump(exclude_unset=True))
    return _user_dto(await uc.update(ctx.tenant_id, user_id, cmd, ctx.user_id))


# ---- roles -------------------------------------------------------------------------------------
async def list_roles(page: PageParams = Depends(), ctx: AuthContext = Depends(get_auth_context),
                     uc: RoleAdministration = Depends(roles_uc)) -> RolePage:
    roles, total = await uc.list(ctx.tenant_id, page.offset, page.limit)
    return RolePage(items=[_role_dto(r) for r in roles], total=total, page=page.page, limit=page.limit,
                    pages=_pages(total, page.limit))


async def create_role(body: RoleCreateRequest, ctx: AuthContext = Depends(get_auth_context),
                      uc: RoleAdministration = Depends(roles_uc)) -> RoleResponse:
    return _role_dto(await uc.create(ctx.tenant_id, body.name, body.permissions))


async def update_role(role_id: uuid.UUID, body: RoleUpdateRequest, ctx: AuthContext = Depends(get_auth_context),
                      uc: RoleAdministration = Depends(roles_uc)) -> RoleResponse:
    return _role_dto(await uc.update(ctx.tenant_id, role_id, body.name, body.permissions))


# ---- internal (service-to-service) -------------------------------------------------------------
async def internal_active_tenants(uc: DirectoryLookup = Depends(lookup_uc)) -> list[InternalTenant]:
    return [InternalTenant(tenant_id=t.tenant_id, name=t.name, subdomain=t.subdomain)
            for t in await uc.active_tenants()]


async def internal_get_user(user_id: uuid.UUID, tenant_id: uuid.UUID = Depends(internal_tenant_id),
                            uc: DirectoryLookup = Depends(lookup_uc)) -> InternalUser:
    u = await uc.user(tenant_id, user_id)
    return InternalUser(user_id=u.user_id, tenant_id=u.tenant_id, email=u.email, full_name=u.full_name,
                        is_active=u.is_active)
