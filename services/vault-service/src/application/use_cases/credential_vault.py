"""Credential vault use cases: store, list (masked), reveal (audited), rotate, delete, audit query."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Callable

from common_errors import AppError, BadRequestError, NotFoundError

from ...domain.entities.credential import AuditEvent, Credential
from ...domain.repositories.interfaces import VaultUnitOfWork
from ...domain.value_objects.audit_action import AuditAction
from ..services.envelope_encryption import EnvelopeCipher
from ..services.ports import CounterStore, RateLimiter, VaultEventPublisher


class TooManyRevealsError(AppError):
    status_code = 429
    error_code = "RATE_LIMITED"


@dataclass(frozen=True)
class RequestMeta:
    actor_user_id: uuid.UUID
    ip_address: str | None
    user_agent: str | None


@dataclass(frozen=True)
class RevealResult:
    vault_id: uuid.UUID
    username: str | None
    password: str
    audit_event_id: uuid.UUID
    clipboard_ttl_seconds: int


class CredentialVault:
    def __init__(self, uow_factory: Callable[[uuid.UUID], VaultUnitOfWork], cipher: EnvelopeCipher,
                 counters: CounterStore, publisher: VaultEventPublisher, limiter: RateLimiter,
                 reveal_limit_per_minute: int = 10, clipboard_ttl_seconds: int = 30):
        self.uow_factory = uow_factory
        self.cipher = cipher
        self.counters = counters
        self.publisher = publisher
        self.limiter = limiter
        self.reveal_limit = reveal_limit_per_minute
        self.clipboard_ttl = clipboard_ttl_seconds

    @staticmethod
    def _audit(tenant_id: uuid.UUID, vault_id: uuid.UUID, action: AuditAction, meta: RequestMeta,
               reason: str | None = None) -> AuditEvent:
        return AuditEvent(tenant_id=tenant_id, vault_id=vault_id, action=action.value,
                          actor_user_id=meta.actor_user_id, ip_address=meta.ip_address,
                          user_agent=(meta.user_agent or "")[:512] or None, reason=reason)

    async def list(self, tenant_id: uuid.UUID, offset: int, limit: int,
                   filters: dict[str, Any]) -> tuple[list[Credential], int]:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.credentials.list(offset, limit, {k: v for k, v in filters.items() if v is not None})

    async def get(self, tenant_id: uuid.UUID, vault_id: uuid.UUID) -> Credential:
        async with self.uow_factory(tenant_id) as uow:
            cred = await uow.credentials.get(vault_id)
        if cred is None:
            raise NotFoundError("Credential not found")
        return cred

    async def store(self, tenant_id: uuid.UUID, data: dict[str, Any], meta: RequestMeta) -> Credential:
        password = data.pop("password")
        sealed = await self.cipher.seal(password)
        cred = Credential(tenant_id=tenant_id, encrypted_password=sealed.ciphertext,
                          encrypted_data_key=sealed.wrapped_data_key, encryption_key_id=sealed.key_id,
                          created_by=meta.actor_user_id, **data)
        async with self.uow_factory(tenant_id) as uow:
            await uow.credentials.add(cred)
            await uow.audit.append(self._audit(tenant_id, cred.vault_id, AuditAction.CREATE, meta))
        await self.counters.adjust(tenant_id, +1)
        return cred

    async def reveal(self, tenant_id: uuid.UUID, vault_id: uuid.UUID, reason: str, meta: RequestMeta) -> RevealResult:
        if not reason or len(reason.strip()) < 5:
            raise BadRequestError("A justification reason (min 5 characters) is required")
        allowed = await self.limiter.hit(f"tenant:{tenant_id}:vault:reveal:{meta.actor_user_id}",
                                         self.reveal_limit, 60)
        if not allowed:
            raise TooManyRevealsError("Reveal rate limit exceeded; try again in a minute")
        async with self.uow_factory(tenant_id) as uow:
            cred = await uow.credentials.get(vault_id)
            if cred is None:
                raise NotFoundError("Credential not found")
            event = self._audit(tenant_id, vault_id, AuditAction.REVEAL, meta, reason.strip())
            # The audit row is written in the same transaction as the read: no audit, no secret.
            await uow.audit.append(event)
            plaintext = await self.cipher.open(cred.encrypted_password, cred.encrypted_data_key,
                                               cred.encryption_key_id)
        await self.publisher.credential_revealed(tenant_id, vault_id, meta.actor_user_id, event.audit_event_id)
        return RevealResult(vault_id, cred.username, plaintext, event.audit_event_id, self.clipboard_ttl)

    async def update(self, tenant_id: uuid.UUID, vault_id: uuid.UUID, changes: dict[str, Any],
                     meta: RequestMeta) -> Credential:
        async with self.uow_factory(tenant_id) as uow:
            cred = await uow.credentials.get(vault_id, for_update=True)
            if cred is None:
                raise NotFoundError("Credential not found")
            action = AuditAction.UPDATE
            if "password" in changes:
                password = changes.pop("password")
                if not password:
                    raise BadRequestError("password cannot be empty")
                sealed = await self.cipher.seal(password)
                cred.rotate(sealed.ciphertext, sealed.wrapped_data_key, sealed.key_id)
                action = AuditAction.ROTATE
            for key, value in changes.items():
                setattr(cred, key, value)
            await uow.credentials.update(cred)
            await uow.audit.append(self._audit(tenant_id, vault_id, action, meta, changes.get("notes")))
        return cred

    async def delete(self, tenant_id: uuid.UUID, vault_id: uuid.UUID, meta: RequestMeta) -> None:
        async with self.uow_factory(tenant_id) as uow:
            if await uow.credentials.get(vault_id, for_update=True) is None:
                raise NotFoundError("Credential not found")
            await uow.credentials.delete(vault_id)
            await uow.audit.append(self._audit(tenant_id, vault_id, AuditAction.DELETE, meta))
        await self.counters.adjust(tenant_id, -1)

    async def audit_logs(self, tenant_id: uuid.UUID, offset: int, limit: int,
                         filters: dict[str, Any]) -> tuple[list[AuditEvent], int]:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.audit.list(offset, limit, {k: v for k, v in filters.items() if v is not None})
