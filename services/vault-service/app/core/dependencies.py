from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Callable

from common_errors import PermissionDeniedError
from fastapi import Depends, Request
from tenant_auth import AuthContext, get_auth_context, has_permission
from tenant_db import Database

from app.models.access_policy import Viewer
from app.services.envelope_encryption import EnvelopeCipher
from app.services.credential_vault import CredentialVault, RequestMeta
from app.services.clients.redis_clients import RedisCredentialCounter, RedisRateLimiter
from app.core.database import uow_factory
from app.services.messaging.vault_event_publisher import RedisVaultEventPublisher
from app.services.ports import PeopleDirectory


@dataclass
class Container:
    db: Database
    cipher: EnvelopeCipher
    counters: RedisCredentialCounter
    publisher: RedisVaultEventPublisher
    limiter: RedisRateLimiter
    reveal_limit: int
    clipboard_ttl: int
    people: PeopleDirectory | None = None


def vault_uc(request: Request) -> CredentialVault:
    c: Container = request.app.state.container
    return CredentialVault(uow_factory(c.db), c.cipher, c.counters, c.publisher, c.limiter,
                           c.reveal_limit, c.clipboard_ttl, c.people)


def client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return request.client.host if request.client else None


def request_meta(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> RequestMeta:
    return RequestMeta(actor_user_id=ctx.user_id, ip_address=client_ip(request),
                       user_agent=request.headers.get("user-agent"), actor_email=ctx.email)


def viewer(ctx: AuthContext = Depends(get_auth_context)) -> Viewer:
    return Viewer.from_auth(ctx)


def vault_permission(action: str) -> Callable[..., Any]:
    """RBAC guard like ``require_permission("vault", action)`` that also records the refusal in the
    Vault audit log, so unauthorized attempts are visible to Tenant Administrators."""

    async def _dependency(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
        if has_permission(ctx.permissions, "vault", action):
            return ctx
        try:
            vault_id: uuid.UUID | None = uuid.UUID(str(request.path_params.get("vault_id")))
        except ValueError:
            vault_id = None
        await vault_uc(request).record_denied(ctx.tenant_id, vault_id, request_meta(request, ctx),
                                              f"{request.method} {request.url.path}: missing vault:{action}")
        raise PermissionDeniedError(f"Access denied: requires 'vault:{action}' permission")

    _dependency.__rbac__ = ("vault", action)  # used by route introspection tests
    return _dependency
