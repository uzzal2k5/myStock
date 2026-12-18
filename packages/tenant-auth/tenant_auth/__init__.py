"""Tenant isolation guard + RBAC dependencies shared by every FastAPI service.

Usage inside a service::

    app.state.tenant_auth = TenantAuth(token_service, redis, internal_token=...)

    @router.get("/vms", dependencies=[Depends(require_permission("vm", "read"))])

``require_permission`` (a) verifies the Bearer JWT, (b) checks that ``X-Tenant-ID`` equals the
signed ``tenant_id`` claim, (c) compares the token's ``perm_v`` with the live Redis version so a
deactivated user or changed role is rejected immediately, and (d) checks the RBAC permission.
"""

from __future__ import annotations

import hmac
import uuid
from typing import Any, Callable

from common_errors import (
    PermissionDeniedError,
    TenantMismatchError,
    TokenRevokedError,
    UnauthorizedError,
)
from fastapi import Depends, Request
from redis.asyncio import Redis

from .permissions import (
    CONTRIBUTOR,
    PERMISSION_CATALOG,
    RESERVED_MODULES,
    TENANT_ADMIN,
    TENANT_ADMIN_PERMISSION,
    TENANT_ROLES,
    TENANT_USER,
    contributor_matrix,
    effective_permissions,
    flatten,
    full_access_matrix,
    has_permission,
    normalise_tenant_role,
    read_only_matrix,
    validate_matrix,
)
from .tokens import AuthContext, TokenService, perm_version_key


class TenantAuth:
    def __init__(self, token_service: TokenService, redis: Redis | None, *, internal_token: str | None = None,
                 platform_admin_key: str | None = None, check_perm_version: bool = True):
        self.tokens = token_service
        self.redis = redis
        self.internal_token = internal_token
        self.platform_admin_key = platform_admin_key
        self.check_perm_version = check_perm_version

    async def authenticate(self, request: Request) -> AuthContext:
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise UnauthorizedError("Missing bearer token")
        ctx = self.tokens.decode(token.strip())

        raw_tenant = request.headers.get("x-tenant-id")
        if not raw_tenant:
            raise TenantMismatchError("X-Tenant-ID header is required")
        if not tenant_header_matches(raw_tenant, ctx):
            raise TenantMismatchError("X-Tenant-ID does not match the authenticated tenant")

        if self.check_perm_version and self.redis is not None:
            current = await self.redis.get(perm_version_key(ctx.tenant_id, ctx.user_id))
            if current is None or int(current) != ctx.perm_v:
                raise TokenRevokedError("Session revoked: permissions changed or account deactivated")

        request.state.auth = ctx
        return ctx


def tenant_header_matches(raw: str, ctx: AuthContext) -> bool:
    """X-Tenant-ID may carry the tenant's UUID or its human-readable Tenant ID (slug)."""
    raw = raw.strip()
    try:
        return uuid.UUID(raw) == ctx.tenant_id
    except ValueError:
        return bool(ctx.tenant_slug) and raw.lower() == ctx.tenant_slug


def _tenant_auth(request: Request) -> TenantAuth:
    auth = getattr(request.app.state, "tenant_auth", None)
    if auth is None:  # pragma: no cover - misconfiguration
        raise RuntimeError("app.state.tenant_auth is not configured")
    return auth


async def get_auth_context(request: Request) -> AuthContext:
    cached = getattr(request.state, "auth", None)
    if isinstance(cached, AuthContext):
        return cached
    return await _tenant_auth(request).authenticate(request)


def require_permission(module: str, action: str) -> Callable[..., Any]:
    if module not in PERMISSION_CATALOG or action not in PERMISSION_CATALOG[module]:
        raise ValueError(f"Unknown permission {module}:{action}")

    async def _dependency(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
        if not has_permission(ctx.permissions, module, action):
            raise PermissionDeniedError(f"Access denied: requires '{module}:{action}' permission")
        return ctx

    _dependency.__rbac__ = (module, action)  # used by route introspection tests
    return _dependency


def require_tenant_admin() -> Callable[..., Any]:
    """Tenant Administrator only: AD/LDAP/SSO, global SMTP, tenant roles of users, audit log."""
    return require_permission("tenant", "admin")


async def require_authenticated(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
    """Any signed-in user of the tenant (used for the user's own settings and the tenant profile)."""
    return ctx


require_authenticated.__rbac__ = ("*", "authenticated")  # explicit: no module permission needed


async def require_internal_service(request: Request) -> None:
    """Service-to-service calls carry X-Internal-Token (bootstrap secret shared via .env/K8s secret)."""
    expected = _tenant_auth(request).internal_token
    supplied = request.headers.get("x-internal-token", "")
    if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
        raise UnauthorizedError("Invalid internal service token")


async def require_platform_admin(request: Request) -> None:
    """SuperAdmin-only operations (tenant onboarding)."""
    expected = _tenant_auth(request).platform_admin_key
    supplied = request.headers.get("x-platform-admin-key", "")
    if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
        raise PermissionDeniedError("Access denied: requires SuperAdmin")


def internal_tenant_id(request: Request) -> uuid.UUID:
    raw = request.headers.get("x-tenant-id") or ""
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise TenantMismatchError("X-Tenant-ID must be a UUID") from exc


__all__ = [
    "AuthContext",
    "CONTRIBUTOR",
    "TENANT_ADMIN",
    "TENANT_ROLES",
    "TENANT_USER",
    "contributor_matrix",
    "effective_permissions",
    "normalise_tenant_role",
    "PERMISSION_CATALOG",
    "RESERVED_MODULES",
    "TENANT_ADMIN_PERMISSION",
    "TenantAuth",
    "TokenService",
    "flatten",
    "full_access_matrix",
    "get_auth_context",
    "has_permission",
    "internal_tenant_id",
    "perm_version_key",
    "read_only_matrix",
    "require_authenticated",
    "require_internal_service",
    "require_permission",
    "require_platform_admin",
    "require_tenant_admin",
    "tenant_header_matches",
    "validate_matrix",
]
