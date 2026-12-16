from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from typing import Any

from ..entities.procurement_record import ProcurementRecord


class ProcurementRepository(ABC):
    @abstractmethod
    async def add(self, record: ProcurementRecord) -> None: ...

    @abstractmethod
    async def get(self, pr_po_id: uuid.UUID, *, for_update: bool = False) -> ProcurementRecord | None: ...

    @abstractmethod
    async def update(self, record: ProcurementRecord) -> None: ...

    @abstractmethod
    async def reference_exists(self, reference_number: str) -> bool: ...

    @abstractmethod
    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[ProcurementRecord], int]: ...

    @abstractmethod
    async def count_open(self) -> dict[str, int]: ...


class ProcurementUnitOfWork(ABC):
    records: ProcurementRepository

    async def __aenter__(self) -> "ProcurementUnitOfWork":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None
