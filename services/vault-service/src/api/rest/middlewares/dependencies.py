from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Request
from tenant_auth import AuthContext, get_auth_context
from tenant_db import Database

from ....application.services.envelope_encryption import EnvelopeCipher
from ....application.use_cases.credential_vault import CredentialVault, RequestMeta
from ....infrastructure.clients.redis_clients import RedisCredentialCounter, RedisRateLimiter
from ....infrastructure.database.db_connection import uow_factory
from ....infrastructure.messaging.vault_event_publisher import RedisVaultEventPublisher


@dataclass
class Container:
    db: Database
    cipher: EnvelopeCipher
    counters: RedisCredentialCounter
    publisher: RedisVaultEventPublisher
    limiter: RedisRateLimiter
    reveal_limit: int
    clipboard_ttl: int


def vault_uc(request: Request) -> CredentialVault:
    c: Container = request.app.state.container
    return CredentialVault(uow_factory(c.db), c.cipher, c.counters, c.publisher, c.limiter,
                           c.reveal_limit, c.clipboard_ttl)


def client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return request.client.host if request.client else None


def request_meta(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> RequestMeta:
    return RequestMeta(actor_user_id=ctx.user_id, ip_address=client_ip(request),
                       user_agent=request.headers.get("user-agent"))
