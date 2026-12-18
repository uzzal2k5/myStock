"""HTTP handlers: translate DTOs <-> use cases. No SQL or business rules here."""

from __future__ import annotations

import math
import uuid

from common_errors import BadRequestError, NotFoundError
from fastapi import Depends, Header, Path, Query, Request
from fastapi.responses import RedirectResponse
from tenant_auth import AuthContext, get_auth_context, internal_tenant_id
from tenant_db import PageParams

from app.services.authenticate_user import LoginResult, LoginUser, RefreshSession
from app.services.directory_lookup import DirectoryLookup
from app.models.audit_entry import Actor, AdminAuditEntry
from app.services.manage_roles import RoleAdministration
from app.services.manage_tenant import TenantAdministration
from app.models.sign_in import METHOD_LABEL, ConnectionTest
from app.services.clients.settings_reader import IdentitySettingsReader
from app.services.sign_in_config import SignInConfiguration
from app.services.manage_users import CreateUserCommand, UpdateUserCommand, UserAdministration
from app.services.onboard_tenant import OnboardTenant, OnboardTenantCommand
from app.services.sso_login import CompleteSsoLogin, StartSsoLogin
from app.models.role import Role
from app.models.user import User
from app.services.tenant_domain import TenantDomainAdministration
from app.models.tenant_domain import challenge_name, challenge_value
from app.schemas.identity_dtos import (
    DirectoryEntry,
    DirectoryPage,
    DomainTenantResponse,
    MyProfileResponse,
    TenantDomainRequest,
    TenantDomainResponse,
    TenantDomainVerifyResponse,
    PublicSignInMethod,
    SignInMethodResponse,
    SignInSaveRequest,
    SignInSaveResponse,
    SignInStatusResponse,
    SignInTestRequest,
    SignInTestResponse,
    TestStepResponse,
    AuditEntryResponse,
    AuditPage,
    TenantProfile,
    TenantRenameRequest,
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
from app.core.dependencies import (
    login_uc,
    lookup_uc,
    onboard_tenant_uc,
    refresh_uc,
    roles_uc,
    sso_complete_uc,
    settings_reader_dep,
    sign_in_config_uc,
    sso_start_uc,
    tenant_admin_uc,
    tenant_domain_uc,
    users_uc,
)


def _user_dto(u: User) -> UserResponse:
    return UserResponse(user_id=u.user_id, tenant_id=u.tenant_id, email=u.email, full_name=u.full_name,
                        auth_provider=u.auth_provider.value, role_id=u.role_id, tenant_role=u.tenant_role.value,
                        is_active=u.is_active, created_at=u.created_at)


def _role_dto(r: Role) -> RoleResponse:
    return RoleResponse(role_id=r.role_id, tenant_id=r.tenant_id, name=r.name,
                        permissions=r.permissions.as_dict(), is_system=r.is_system)


def _token_dto(result: LoginResult) -> TokenResponse:
    t = result.tokens
    return TokenResponse(
        access_token=t.access_token, refresh_token=t.refresh_token, token_type=t.token_type,
        expires_in=t.expires_in,
        user=LoginUserDto(user_id=result.user.user_id, tenant_id=result.user.tenant_id, tenant=result.tenant.slug,
                          tenant_name=result.tenant.name, email=result.user.email,
                          role=result.role.name if result.role else None,
                          tenant_role=result.user.tenant_role.value,
                          auth_provider=result.user.auth_provider.value, full_name=result.user.full_name),
    )


def _actor(ctx: AuthContext) -> Actor:
    return Actor(user_id=ctx.user_id, email=ctx.email, is_tenant_admin=ctx.is_tenant_admin)


def _audit_dto(e: AdminAuditEntry) -> AuditEntryResponse:
    return AuditEntryResponse(audit_id=e.audit_id, action=e.action, target_type=e.target_type,
                              target_id=e.target_id, actor_id=e.actor_id, actor_email=e.actor_email,
                              details=e.details, source_ip=e.source_ip, user_agent=e.user_agent,
                              correlation_id=e.correlation_id, created_at=e.created_at)


def _pages(total: int, limit: int) -> int:
    return math.ceil(total / limit) if total else 0


# ---- tenants -----------------------------------------------------------------------------------
async def onboard_tenant(body: TenantCreateRequest, uc: OnboardTenant = Depends(onboard_tenant_uc)) -> TenantResponse:
    r = await uc.execute(OnboardTenantCommand(**body.model_dump()))
    return TenantResponse(**r.__dict__)


# ---- authentication ----------------------------------------------------------------------------
def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return (forwarded or (request.client.host if request.client else ""))[:64] or None


async def login(body: LoginRequest, request: Request,
                x_tenant_id: str | None = Header(None, alias="X-Tenant-ID", max_length=63),
                uc: LoginUser = Depends(login_uc)) -> TokenResponse:
    tenant_ref = body.tenant or x_tenant_id
    if not tenant_ref:
        raise BadRequestError("Tenant ID is required")
    return _token_dto(await uc.execute(tenant_ref, body.email, body.password, body.provider, _client_ip(request)))


async def sign_in_methods(tenant: str = Query(..., min_length=1, max_length=63),
                          reader: IdentitySettingsReader = Depends(settings_reader_dep),
                          uc: TenantAdministration = Depends(tenant_admin_uc)) -> PublicSignInMethod:
    """Public: which sign-in the login page should offer. Unknown tenants look like local-only ones."""
    local = PublicSignInMethod(method="local", label="Portal password")
    found = await uc.find(tenant)
    if found is None:
        return local
    try:
        active = await reader.active_method(found.tenant_id)
    except Exception:
        return local
    if active is None:
        return local
    if active == "sso":
        conf = await reader.method_settings(found.tenant_id, "sso")
        return PublicSignInMethod(method="sso", label=conf.get("display_name") or METHOD_LABEL["sso"],
                                  sso_provider=conf.get("provider"))
    return PublicSignInMethod(method=active, label=METHOD_LABEL[active])


async def refresh(body: RefreshRequest, uc: RefreshSession = Depends(refresh_uc)) -> TokenResponse:
    return _token_dto(await uc.execute(body.refresh_token))


async def sso_authorize(provider: str, tenant: str | None = Query(None, max_length=63),
                        tenant_id: str | None = Query(None, max_length=63),
                        uc: StartSsoLogin = Depends(sso_start_uc)) -> RedirectResponse:
    tenant_ref = tenant or tenant_id
    if not tenant_ref:
        raise BadRequestError("tenant is required")
    return RedirectResponse(await uc.execute(tenant_ref, provider), status_code=307)


async def sso_callback(provider: str, body: SsoCallbackRequest,
                       uc: CompleteSsoLogin = Depends(sso_complete_uc)) -> TokenResponse:
    return _token_dto(await uc.execute(provider, body.code, body.state))


# ---- users -------------------------------------------------------------------------------------
async def list_users(q: str | None = Query(None, max_length=100), is_active: bool | None = None,
                     auth_provider: str | None = Query(None, pattern="^(local|ad|ldap|sso)$"),
                     tenant_role: str | None = Query(None, pattern="^(tenant_admin|contributor|tenant_user)$"),
                     page: PageParams = Depends(), ctx: AuthContext = Depends(get_auth_context),
                     uc: UserAdministration = Depends(users_uc)) -> UserPage:
    users, total = await uc.list(ctx.tenant_id, page.offset, page.limit,
                                 {"q": q, "is_active": is_active, "auth_provider": auth_provider,
                                  "tenant_role": tenant_role})
    return UserPage(items=[_user_dto(u) for u in users], total=total, page=page.page, limit=page.limit,
                    pages=_pages(total, page.limit))


async def get_user(user_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                   uc: UserAdministration = Depends(users_uc)) -> UserResponse:
    return _user_dto(await uc.get(ctx.tenant_id, user_id))


async def create_user(body: UserCreateRequest, ctx: AuthContext = Depends(get_auth_context),
                      uc: UserAdministration = Depends(users_uc)) -> UserResponse:
    return _user_dto(await uc.create(ctx.tenant_id, CreateUserCommand(**body.model_dump()), _actor(ctx)))


async def update_user(user_id: uuid.UUID, body: UserUpdateRequest, ctx: AuthContext = Depends(get_auth_context),
                      uc: UserAdministration = Depends(users_uc)) -> UserResponse:
    cmd = UpdateUserCommand(**body.model_dump(exclude_unset=True))
    return _user_dto(await uc.update(ctx.tenant_id, user_id, cmd, _actor(ctx)))


# ---- roles -------------------------------------------------------------------------------------
async def list_roles(page: PageParams = Depends(), ctx: AuthContext = Depends(get_auth_context),
                     uc: RoleAdministration = Depends(roles_uc)) -> RolePage:
    roles, total = await uc.list(ctx.tenant_id, page.offset, page.limit)
    return RolePage(items=[_role_dto(r) for r in roles], total=total, page=page.page, limit=page.limit,
                    pages=_pages(total, page.limit))


async def create_role(body: RoleCreateRequest, ctx: AuthContext = Depends(get_auth_context),
                      uc: RoleAdministration = Depends(roles_uc)) -> RoleResponse:
    return _role_dto(await uc.create(ctx.tenant_id, body.name, body.permissions, _actor(ctx)))


async def update_role(role_id: uuid.UUID, body: RoleUpdateRequest, ctx: AuthContext = Depends(get_auth_context),
                      uc: RoleAdministration = Depends(roles_uc)) -> RoleResponse:
    return _role_dto(await uc.update(ctx.tenant_id, role_id, body.name, body.permissions, _actor(ctx)))


# ---- tenant profile & admin audit log ------------------------------------------------------------
async def get_tenant(ctx: AuthContext = Depends(get_auth_context),
                     uc: TenantAdministration = Depends(tenant_admin_uc)) -> TenantProfile:
    t = await uc.profile(ctx.tenant_id)
    return TenantProfile(tenant_id=t.tenant_id, tenant=t.slug, name=t.name, status=t.status, created_at=t.created_at)


async def rename_tenant(body: TenantRenameRequest, ctx: AuthContext = Depends(get_auth_context),
                        uc: TenantAdministration = Depends(tenant_admin_uc)) -> TenantProfile:
    t = await uc.rename(ctx.tenant_id, body.name, _actor(ctx))
    return TenantProfile(tenant_id=t.tenant_id, tenant=t.slug, name=t.name, status=t.status, created_at=t.created_at)


def _domain_dto(t, include_secret: bool) -> TenantDomainResponse:
    show = include_secret and t.custom_domain and t.domain_token and t.domain_status != "verified"
    return TenantDomainResponse(
        tenant=t.slug, custom_domain=t.custom_domain, status=t.domain_status, updated_at=t.domain_updated_at,
        verified_at=t.domain_verified_at,
        txt_name=challenge_name(t.custom_domain) if show else None,
        txt_value=challenge_value(t.domain_token) if show else None)


async def get_tenant_domain(ctx: AuthContext = Depends(get_auth_context),
                            uc: TenantDomainAdministration = Depends(tenant_domain_uc)) -> TenantDomainResponse:
    return _domain_dto(await uc.get(ctx.tenant_id), ctx.is_tenant_admin)


async def set_tenant_domain(body: TenantDomainRequest, ctx: AuthContext = Depends(get_auth_context),
                            uc: TenantDomainAdministration = Depends(tenant_domain_uc)) -> TenantDomainResponse:
    return _domain_dto(await uc.set_domain(ctx.tenant_id, body.domain, body.confirm, _actor(ctx)), True)


async def verify_tenant_domain(ctx: AuthContext = Depends(get_auth_context),
                               uc: TenantDomainAdministration = Depends(tenant_domain_uc)) -> TenantDomainVerifyResponse:
    tenant, ok = await uc.verify(ctx.tenant_id, _actor(ctx))
    message = ("Domain verified." if ok else
               "The TXT record was not found yet. DNS changes can take up to an hour to appear; try again later.")
    return TenantDomainVerifyResponse(verified=ok, message=message, domain=_domain_dto(tenant, True))


async def remove_tenant_domain(confirm: str = Query(..., min_length=1, max_length=255),
                               ctx: AuthContext = Depends(get_auth_context),
                               uc: TenantDomainAdministration = Depends(tenant_domain_uc)) -> TenantDomainResponse:
    return _domain_dto(await uc.remove(ctx.tenant_id, confirm, _actor(ctx)), True)


async def tenant_for_domain(domain: str = Query(..., min_length=1, max_length=255),
                            uc: TenantDomainAdministration = Depends(tenant_domain_uc)) -> DomainTenantResponse:
    tenant = await uc.tenant_for_host(domain)
    if tenant is None:
        raise NotFoundError("No organisation uses this domain")
    return DomainTenantResponse(tenant=tenant.slug)


async def my_profile(ctx: AuthContext = Depends(get_auth_context),
                     uc: DirectoryLookup = Depends(lookup_uc)) -> MyProfileResponse:
    user, role, tenant = await uc.profile(ctx.tenant_id, ctx.user_id)
    return MyProfileResponse(
        user_id=user.user_id, email=user.email, full_name=user.full_name, username=user.email.split("@", 1)[0],
        auth_provider=user.auth_provider.value, tenant_role=user.tenant_role.value, role=role,
        tenant=tenant.slug, tenant_name=tenant.name, created_at=user.created_at)


async def list_audit(target_type: str | None = Query(None, pattern="^(user|role|tenant|auth|signin)$"),
                     action: str | None = Query(None, max_length=100, pattern=r"^[a-z_.]+$"),
                     page: PageParams = Depends(), ctx: AuthContext = Depends(get_auth_context),
                     uc: TenantAdministration = Depends(tenant_admin_uc)) -> AuditPage:
    items, total = await uc.audit_log(ctx.tenant_id, page.offset, page.limit,
                                      {"target_type": target_type, "action": action})
    return AuditPage(items=[_audit_dto(e) for e in items], total=total, page=page.page, limit=page.limit,
                     pages=_pages(total, page.limit))


# ---- internal (service-to-service) -------------------------------------------------------------
async def directory(q: str | None = Query(None, max_length=100), limit: int = Query(200, ge=1, le=500),
                    ctx: AuthContext = Depends(get_auth_context),
                    uc: DirectoryLookup = Depends(lookup_uc)) -> DirectoryPage:
    return DirectoryPage(items=[DirectoryEntry(user_id=u.user_id, email=u.email, full_name=u.full_name)
                                for u in await uc.active_users(ctx.tenant_id, q, limit)])


async def internal_active_tenants(uc: DirectoryLookup = Depends(lookup_uc)) -> list[InternalTenant]:
    return [InternalTenant(tenant_id=t.tenant_id, name=t.name, slug=t.slug)
            for t in await uc.active_tenants()]


async def internal_get_user(user_id: uuid.UUID, tenant_id: uuid.UUID = Depends(internal_tenant_id),
                            uc: DirectoryLookup = Depends(lookup_uc)) -> InternalUser:
    u = await uc.user(tenant_id, user_id)
    return InternalUser(user_id=u.user_id, tenant_id=u.tenant_id, email=u.email, full_name=u.full_name,
                        is_active=u.is_active)


async def internal_list_users(q: str | None = Query(None, max_length=100), limit: int = Query(200, ge=1, le=500),
                              tenant_id: uuid.UUID = Depends(internal_tenant_id),
                              uc: DirectoryLookup = Depends(lookup_uc)) -> list[InternalUser]:
    return [InternalUser(user_id=u.user_id, tenant_id=u.tenant_id, email=u.email, full_name=u.full_name,
                         is_active=u.is_active) for u in await uc.active_users(tenant_id, q, limit)]


# ---- sign-in configuration (Tenant Administrator) ------------------------------------------------
def _test_dto(report: ConnectionTest) -> SignInTestResponse:
    return SignInTestResponse(ok=report.ok, summary=report.summary,
                              steps=[TestStepResponse(ok=s.ok, message=s.message) for s in report.steps])


async def _status(uc: SignInConfiguration, tenant_id) -> SignInStatusResponse:
    methods = await uc.status(tenant_id)
    return SignInStatusResponse(
        active_method=next((m.method for m in methods if m.enabled), None),
        methods=[SignInMethodResponse(method=m.method, label=m.label, enabled=m.enabled, configured=m.configured,
                                      values=m.values) for m in methods])


async def get_sign_in(ctx: AuthContext = Depends(get_auth_context),
                      uc: SignInConfiguration = Depends(sign_in_config_uc)) -> SignInStatusResponse:
    return await _status(uc, ctx.tenant_id)


async def test_sign_in(body: SignInTestRequest, method: str = Path(pattern="^(ad|ldap|sso)$"),
                       ctx: AuthContext = Depends(get_auth_context),
                       uc: SignInConfiguration = Depends(sign_in_config_uc)) -> SignInTestResponse:
    report = await uc.test(ctx.tenant_id, method, body.values, _actor(ctx),
                           str(body.test_email) if body.test_email else None, body.test_password)
    return _test_dto(report)


async def save_sign_in(body: SignInSaveRequest, method: str = Path(pattern="^(ad|ldap|sso)$"),
                       ctx: AuthContext = Depends(get_auth_context),
                       uc: SignInConfiguration = Depends(sign_in_config_uc)) -> SignInSaveResponse:
    report = await uc.save(ctx.tenant_id, method, body.values, body.enabled, _actor(ctx))
    status = await _status(uc, ctx.tenant_id)
    label = METHOD_LABEL[method]
    if body.enabled:
        message = (f"{label} is saved and enabled. Regular users now sign in with it; local Tenant "
                   "Administrators can still use their password.")
    else:
        message = f"{label} is saved and disabled."
        if status.active_method is None:
            message += " Everyone signs in with portal passwords."
    return SignInSaveResponse(**status.model_dump(), message=message, test=_test_dto(report) if report else None)
