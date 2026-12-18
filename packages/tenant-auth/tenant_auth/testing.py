"""Helpers for issuing test JWTs that pass TenantAuth (including the perm_v check)."""

from __future__ import annotations

import uuid
from typing import Iterable

from redis.asyncio import Redis

from .permissions import TENANT_ADMIN_PERMISSION, flatten, full_access_matrix
from .tokens import TokenService, perm_version_key

TEST_JWT_SECRET = "test-secret-key-that-is-long-enough-for-hs256-signing"


async def make_auth_headers(
    tokens: TokenService,
    redis: Redis,
    *,
    tenant_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    permissions: Iterable[str] | None = None,
    perm_v: int = 1,
    email: str = "tester@example.com",
    tenant_admin: bool = True,
    tenant_slug: str | None = None,
    tenant_role: str | None = None,
) -> dict[str, str]:
    tenant_id = tenant_id or uuid.uuid4()
    user_id = user_id or uuid.uuid4()
    perms = list(permissions) if permissions is not None else flatten(full_access_matrix())
    if tenant_admin and permissions is None:
        perms.append(TENANT_ADMIN_PERMISSION)
    await redis.set(perm_version_key(tenant_id, user_id), perm_v)
    token = tokens.issue_access_token(
        user_id=user_id, tenant_id=tenant_id, role_id=uuid.uuid4(), role="Tester",
        email=email, permissions=perms, perm_v=perm_v, tenant_slug=tenant_slug,
        tenant_role=tenant_role or ("tenant_admin" if TENANT_ADMIN_PERMISSION in perms else "tenant_user"),
    )
    return {"Authorization": f"Bearer {token}", "X-Tenant-ID": str(tenant_id)}
