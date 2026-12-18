"""JWT issuance (Identity Service only) and verification (every service)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from common_errors import UnauthorizedError


@dataclass(frozen=True)
class AuthContext:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role_id: uuid.UUID | None
    role: str | None
    email: str | None
    permissions: frozenset[str] = field(default_factory=frozenset)
    perm_v: int = 0
    tenant_slug: str | None = None  # human-readable Tenant ID, e.g. "acme-corp"
    tenant_role: str | None = None  # "tenant_admin" | "contributor" | "tenant_user"

    @property
    def is_tenant_admin(self) -> bool:
        return "tenant:admin" in self.permissions

    @property
    def is_contributor(self) -> bool:
        return not self.is_tenant_admin and self.tenant_role == "contributor"

    @property
    def effective_tenant_role(self) -> str:
        """tenant_admin, contributor or tenant_user; anything unknown is treated as tenant_user."""
        if self.is_tenant_admin:
            return "tenant_admin"
        return "contributor" if self.is_contributor else "tenant_user"

    @property
    def actor(self) -> str:
        return str(self.user_id)


def perm_version_key(tenant_id: Any, user_id: Any) -> str:
    return f"tenant:{tenant_id}:user:{user_id}:perm_v"


class TokenService:
    def __init__(self, secret: str, algorithm: str = "HS256", issuer: str = "identity-service",
                 audience: str = "mystock-platform", access_ttl_seconds: int = 3600):
        if not secret or len(secret) < 32:
            raise ValueError("JWT secret must be at least 32 characters")
        self.secret = secret
        self.algorithm = algorithm
        self.issuer = issuer
        self.audience = audience
        self.access_ttl_seconds = access_ttl_seconds

    def issue_access_token(self, *, user_id: Any, tenant_id: Any, role_id: Any, role: str | None,
                           email: str | None, permissions: list[str], perm_v: int,
                           tenant_slug: str | None = None, tenant_role: str | None = None) -> str:
        now = datetime.now(timezone.utc)
        claims = {
            "sub": str(user_id),
            "tenant_id": str(tenant_id),
            "tenant": tenant_slug,
            "tenant_role": tenant_role,
            "role_id": str(role_id) if role_id else None,
            "role": role,
            "email": email,
            "permissions": permissions,
            "perm_v": perm_v,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=self.access_ttl_seconds)).timestamp()),
            "iss": self.issuer,
            "aud": self.audience,
            "jti": str(uuid.uuid4()),
            "typ": "access",
        }
        return jwt.encode(claims, self.secret, algorithm=self.algorithm)

    def decode(self, token: str) -> AuthContext:
        try:
            claims = jwt.decode(
                token,
                self.secret,
                algorithms=[self.algorithm],
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["exp", "sub", "tenant_id", "iat"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise UnauthorizedError("Access token expired") from exc
        except jwt.PyJWTError as exc:
            raise UnauthorizedError("Invalid access token") from exc
        if claims.get("typ") != "access":
            raise UnauthorizedError("Invalid token type")
        try:
            return AuthContext(
                user_id=uuid.UUID(claims["sub"]),
                tenant_id=uuid.UUID(claims["tenant_id"]),
                role_id=uuid.UUID(claims["role_id"]) if claims.get("role_id") else None,
                role=claims.get("role"),
                email=claims.get("email"),
                permissions=frozenset(claims.get("permissions") or []),
                perm_v=int(claims.get("perm_v") or 0),
                tenant_slug=claims.get("tenant") or None,
                tenant_role=claims.get("tenant_role") or None,
            )
        except (ValueError, TypeError) as exc:
            raise UnauthorizedError("Malformed token claims") from exc
