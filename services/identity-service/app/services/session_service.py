"""JWT pair issuance, refresh-token rotation and permission-version (perm_v) revocation."""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass

from redis.asyncio import Redis
from tenant_auth import TENANT_ADMIN_PERMISSION, TokenService, flatten, full_access_matrix, perm_version_key

from app.models.role import Role
from app.models.user import User


def _refresh_key(token: str) -> str:
    return "refresh:" + hashlib.sha256(token.encode()).hexdigest()


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int
    token_type: str = "bearer"


class SessionService:
    def __init__(self, redis: Redis, tokens: TokenService, refresh_ttl_seconds: int):
        self.redis = redis
        self.tokens = tokens
        self.refresh_ttl = refresh_ttl_seconds

    async def current_perm_version(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> int:
        key = perm_version_key(tenant_id, user_id)
        await self.redis.setnx(key, 1)
        return int(await self.redis.get(key))

    async def revoke_user_sessions(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> int:
        """Invalidate every outstanding access token for the user (TC-SEC-03)."""
        return int(await self.redis.incr(perm_version_key(tenant_id, user_id)))

    @staticmethod
    def effective_permissions(user: User, role: Role | None) -> list[str]:
        """Tenant Administrators hold every permission plus ``tenant:admin``; Tenant Users hold
        exactly what their assigned role grants (a role can never grant ``tenant:admin``)."""
        if user.is_tenant_admin:
            return sorted({*flatten(full_access_matrix()), TENANT_ADMIN_PERMISSION})
        return role.permissions.flatten() if role else []

    async def issue(self, user: User, role: Role | None, tenant_slug: str | None = None) -> TokenPair:
        perm_v = await self.current_perm_version(user.tenant_id, user.user_id)
        access = self.tokens.issue_access_token(
            user_id=user.user_id,
            tenant_id=user.tenant_id,
            role_id=role.role_id if role else None,
            role=role.name if role else None,
            email=user.email,
            permissions=self.effective_permissions(user, role),
            perm_v=perm_v,
            tenant_slug=tenant_slug,
            tenant_role=user.tenant_role.value,
        )
        refresh = str(uuid.UUID(bytes=secrets.token_bytes(16), version=4))
        await self.redis.setex(
            _refresh_key(refresh),
            self.refresh_ttl,
            json.dumps({"tenant_id": str(user.tenant_id), "user_id": str(user.user_id)}),
        )
        return TokenPair(access, refresh, self.tokens.access_ttl_seconds)

    async def consume_refresh_token(self, token: str) -> tuple[uuid.UUID, uuid.UUID] | None:
        """One-time use: the presented refresh token is deleted (rotation)."""
        raw = await self.redis.getdel(_refresh_key(token))
        if raw is None:
            return None
        data = json.loads(raw)
        return uuid.UUID(data["tenant_id"]), uuid.UUID(data["user_id"])

    async def store_sso_state(self, state: str, payload: dict, ttl: int = 600) -> None:
        await self.redis.setex(f"sso_state:{state}", ttl, json.dumps(payload))

    async def pop_sso_state(self, state: str) -> dict | None:
        raw = await self.redis.getdel(f"sso_state:{state}")
        return json.loads(raw) if raw else None
