from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from typing import Any

from app.models.procurement_record import Requisition


class RequisitionRepository(ABC):
    @abstractmethod
    async def add(self, req: Requisition) -> None: ...

    @abstractmethod
    async def get(self, pr_id: uuid.UUID, *, for_update: bool = False) -> Requisition | None: ...

    @abstractmethod
    async def save(self, req: Requisition) -> None: ...

    @abstractmethod
    async def pr_number_exists(self, pr_number: str, exclude: uuid.UUID | None = None) -> bool: ...

    @abstractmethod
    async def po_number_exists(self, po_number: str, exclude: uuid.UUID | None = None) -> bool: ...

    @abstractmethod
    async def list(self, offset: int, limit: int, filters: dict[str, Any], *,
                   with_items: bool = False) -> tuple[list[Requisition], int]: ...

    @abstractmethod
    async def status_counts(self) -> dict[str, Any]: ...


class AuditRepository(ABC):
    @abstractmethod
    async def add(self, entry: dict[str, Any]) -> None: ...

    @abstractmethod
    async def list(self, pr_id: uuid.UUID | None, offset: int, limit: int) -> tuple[list[dict[str, Any]], int]: ...


class ProcurementUnitOfWork(ABC):
    requisitions: RequisitionRepository
    audit: AuditRepository

    async def __aenter__(self) -> "ProcurementUnitOfWork":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None
