from __future__ import annotations

import uuid
from abc import ABC, abstractmethod

from ..entities.tenant_setting import SearchDocument, SearchHit, TenantSetting


class SettingsRepository(ABC):
    @abstractmethod
    async def get(self, category: str, key: str) -> TenantSetting | None: ...

    @abstractmethod
    async def upsert(self, setting: TenantSetting) -> TenantSetting: ...

    @abstractmethod
    async def delete(self, category: str, key: str) -> bool: ...

    @abstractmethod
    async def list(self, category: str | None = None) -> list[TenantSetting]: ...


class SearchIndex(ABC):
    @abstractmethod
    async def upsert(self, doc: SearchDocument) -> None: ...

    @abstractmethod
    async def delete(self, tenant_id: uuid.UUID, module: str, record_id: str) -> None: ...

    @abstractmethod
    async def search(self, tenant_id: uuid.UUID, query: str, modules: list[str] | None,
                     limit: int) -> tuple[list[SearchHit], int, int]: ...


class SystemUnitOfWork(ABC):
    settings: SettingsRepository

    async def __aenter__(self) -> "SystemUnitOfWork":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None
