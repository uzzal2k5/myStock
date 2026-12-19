from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from typing import Any

from app.models.credential import AuditEvent, Credential, CredentialShare


class CredentialRepository(ABC):
    @abstractmethod
    async def add(self, credential: Credential) -> None: ...

    @abstractmethod
    async def get(self, vault_id: uuid.UUID, *, for_update: bool = False) -> Credential | None: ...

    @abstractmethod
    async def update(self, credential: Credential) -> None: ...

    @abstractmethod
    async def delete(self, vault_id: uuid.UUID) -> None: ...

    @abstractmethod
    async def list(self, offset: int, limit: int, filters: dict[str, Any],
                   visible_to: uuid.UUID | None = None,
                   search_usernames: bool = True) -> tuple[list[Credential], int]:
        """``visible_to``: only Global credentials, the user's own and those shared with them
        (None = every credential, for Tenant Administrators)."""


class ShareRepository(ABC):
    @abstractmethod
    async def for_credentials(self, vault_ids: list[uuid.UUID]) -> list[CredentialShare]: ...

    @abstractmethod
    async def is_shared_with(self, vault_id: uuid.UUID, user_id: uuid.UUID) -> bool: ...

    @abstractmethod
    async def add(self, share: CredentialShare) -> bool:
        """False when the credential was already shared with that person."""

    @abstractmethod
    async def remove(self, vault_id: uuid.UUID, user_id: uuid.UUID) -> bool: ...

    @abstractmethod
    async def remove_all(self, vault_id: uuid.UUID) -> list[uuid.UUID]: ...


class AuditLogRepository(ABC):
    @abstractmethod
    async def append(self, event: AuditEvent) -> None: ...

    @abstractmethod
    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[AuditEvent], int]: ...


class VaultUnitOfWork(ABC):
    credentials: CredentialRepository
    shares: ShareRepository
    audit: AuditLogRepository

    async def __aenter__(self) -> "VaultUnitOfWork":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None
