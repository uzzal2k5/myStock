"""Route definitions & versioning: /api/v1/identity (public) and /internal/v1 (service mesh only)."""

from fastapi import APIRouter, Depends
from tenant_auth import (
    require_authenticated,
    require_internal_service,
    require_permission,
    require_platform_admin,
    require_tenant_admin,
)

from app.routes import identity_controllers as c
from app.schemas.identity_dtos import (
    DirectoryPage,
    DomainTenantResponse,
    MyProfileResponse,
    TenantDomainResponse,
    TenantDomainVerifyResponse,
    PublicSignInMethod,
    SignInSaveResponse,
    SignInStatusResponse,
    SignInTestResponse,
    AuditPage,
    TenantProfile,
    InternalTenant,
    InternalUser,
    RolePage,
    RoleResponse,
    TenantResponse,
    TokenResponse,
    UserPage,
    UserResponse,
)

router = APIRouter(prefix="/api/v1/identity", tags=["identity"])

# SuperAdmin
router.add_api_route("/tenants", c.onboard_tenant, methods=["POST"], status_code=201,
                     response_model=TenantResponse, dependencies=[Depends(require_platform_admin)])

# Public authentication endpoints
router.add_api_route("/auth/login", c.login, methods=["POST"], response_model=TokenResponse)
router.add_api_route("/auth/methods", c.sign_in_methods, methods=["GET"], response_model=PublicSignInMethod)
router.add_api_route("/auth/domain-tenant", c.tenant_for_domain, methods=["GET"],
                     response_model=DomainTenantResponse)
router.add_api_route("/auth/refresh", c.refresh, methods=["POST"], response_model=TokenResponse)
router.add_api_route("/auth/sso/{provider}/authorize", c.sso_authorize, methods=["GET"], status_code=307)
router.add_api_route("/auth/sso/{provider}/callback", c.sso_callback, methods=["POST"],
                     response_model=TokenResponse)

# Users
router.add_api_route("/users", c.list_users, methods=["GET"], response_model=UserPage,
                     dependencies=[Depends(require_permission("users", "read"))])
router.add_api_route("/users", c.create_user, methods=["POST"], status_code=201, response_model=UserResponse,
                     dependencies=[Depends(require_permission("users", "write"))])
router.add_api_route("/users/{user_id}", c.get_user, methods=["GET"], response_model=UserResponse,
                     dependencies=[Depends(require_permission("users", "read"))])
router.add_api_route("/users/{user_id}", c.update_user, methods=["PATCH"], response_model=UserResponse,
                     dependencies=[Depends(require_permission("users", "write"))])

# Roles
router.add_api_route("/roles", c.list_roles, methods=["GET"], response_model=RolePage,
                     dependencies=[Depends(require_permission("roles", "read"))])
router.add_api_route("/roles", c.create_role, methods=["POST"], status_code=201, response_model=RoleResponse,
                     dependencies=[Depends(require_permission("roles", "write"))])
router.add_api_route("/roles/{role_id}", c.update_role, methods=["PATCH"], response_model=RoleResponse,
                     dependencies=[Depends(require_permission("roles", "write"))])

# Tenant profile (any signed-in user can read it; only a Tenant Administrator can rename it)
router.add_api_route("/tenant", c.get_tenant, methods=["GET"], response_model=TenantProfile,
                     dependencies=[Depends(require_authenticated)])
router.add_api_route("/tenant", c.rename_tenant, methods=["PATCH"], response_model=TenantProfile,
                     dependencies=[Depends(require_tenant_admin())])

# Personalise Tenant Domain: everyone signed in can see it; only a Tenant Administrator changes it.
router.add_api_route("/tenant/domain", c.get_tenant_domain, methods=["GET"], response_model=TenantDomainResponse,
                     dependencies=[Depends(require_authenticated)])
router.add_api_route("/tenant/domain", c.set_tenant_domain, methods=["PUT"], response_model=TenantDomainResponse,
                     dependencies=[Depends(require_tenant_admin())])
router.add_api_route("/tenant/domain/verify", c.verify_tenant_domain, methods=["POST"],
                     response_model=TenantDomainVerifyResponse, dependencies=[Depends(require_tenant_admin())])
router.add_api_route("/tenant/domain", c.remove_tenant_domain, methods=["DELETE"], response_model=TenantDomainResponse,
                     dependencies=[Depends(require_tenant_admin())])

# Active colleagues for person pickers (any signed-in member; no roles, settings or audit data)
router.add_api_route("/directory", c.directory, methods=["GET"], response_model=DirectoryPage,
                     dependencies=[Depends(require_authenticated)])

# The signed-in user's own profile (top-right profile panel)
router.add_api_route("/me", c.my_profile, methods=["GET"], response_model=MyProfileResponse,
                     dependencies=[Depends(require_authenticated)])

# Sign-in configuration: AD, LDAP or SSO, one active at a time (Tenant Administrator only)
router.add_api_route("/sign-in", c.get_sign_in, methods=["GET"], response_model=SignInStatusResponse,
                     dependencies=[Depends(require_tenant_admin())])
router.add_api_route("/sign-in/{method}/test", c.test_sign_in, methods=["POST"], response_model=SignInTestResponse,
                     dependencies=[Depends(require_tenant_admin())])
router.add_api_route("/sign-in/{method}", c.save_sign_in, methods=["PUT"], response_model=SignInSaveResponse,
                     dependencies=[Depends(require_tenant_admin())])

# Admin audit log (users, roles, tenant profile)
router.add_api_route("/audit", c.list_audit, methods=["GET"], response_model=AuditPage,
                     dependencies=[Depends(require_tenant_admin())])

internal_router = APIRouter(prefix="/internal/v1", tags=["internal"], include_in_schema=False,
                            dependencies=[Depends(require_internal_service)])
internal_router.add_api_route("/tenants/active", c.internal_active_tenants, methods=["GET"],
                              response_model=list[InternalTenant])
internal_router.add_api_route("/users", c.internal_list_users, methods=["GET"],
                              response_model=list[InternalUser])
internal_router.add_api_route("/users/{user_id}", c.internal_get_user, methods=["GET"],
                              response_model=InternalUser)

PUBLIC_PATHS = {
    "/api/v1/identity/tenants",
    "/api/v1/identity/auth/login",
    "/api/v1/identity/auth/methods",
    "/api/v1/identity/auth/domain-tenant",
    "/api/v1/identity/auth/refresh",
    "/api/v1/identity/auth/sso/{provider}/authorize",
    "/api/v1/identity/auth/sso/{provider}/callback",
}
