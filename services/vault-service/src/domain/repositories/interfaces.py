from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from typing import Any

from ..entities.credential import AuditEvent, Credential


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
    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[Credential], int]: ...


class AuditLogRepository(ABC):
    @abstractmethod
    async def append(self, event: AuditEvent) -> None: ...

    @abstractmethod
    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[AuditEvent], int]: ...


class VaultUnitOfWork(ABC):
    credentials: CredentialRepository
    audit: AuditLogRepository

    async def __aenter__(self) -> "VaultUnitOfWork":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None
