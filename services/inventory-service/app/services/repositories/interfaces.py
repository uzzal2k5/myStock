from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from datetime import date, datetime
from typing import Any, Generic, TypeVar

from app.models.assets import Asset, ExpiringItem, HardwareAssignment

A = TypeVar("A", bound=Asset)


class AssetRepository(ABC, Generic[A]):
    @abstractmethod
    async def add(self, asset: A) -> None: ...

    @abstractmethod
    async def get(self, asset_id: uuid.UUID, *, for_update: bool = False) -> A | None: ...

    @abstractmethod
    async def update(self, asset: A) -> None: ...

    @abstractmethod
    async def delete(self, asset_id: uuid.UUID) -> bool: ...

    @abstractmethod
    async def list(self, offset: int, limit: int, filters: dict[str, Any], q: str | None) -> tuple[list[A], int]: ...

    @abstractmethod
    async def exists(self, **criteria: Any) -> bool: ...

    @abstractmethod
    async def count_by(self, column: str) -> dict[str, int]: ...


class AssignmentRepository(ABC):
    @abstractmethod
    async def add(self, record: HardwareAssignment) -> None: ...

    @abstractmethod
    async def history(self, hardware_id: uuid.UUID) -> list[HardwareAssignment]: ...


class ExpiryQuery(ABC):
    @abstractmethod
    async def expiring_between(self, start: date, end: date) -> list[ExpiringItem]: ...


class AnalyticsQuery(ABC):
    """Read-only aggregates for the dashboard (tenant-scoped like every other repository)."""

    @abstractmethod
    async def vm_capacity(self) -> dict[str, int]: ...

    @abstractmethod
    async def license_seats(self, limit: int) -> list[dict[str, Any]]: ...

    @abstractmethod
    async def seat_totals(self) -> dict[str, int]: ...

    @abstractmethod
    async def assignment_activity(self, since: datetime) -> list[tuple[date, str, int]]: ...


class VmOsOptionRepository(ABC):
    @abstractmethod
    async def list(self) -> list[str]: ...

    @abstractmethod
    async def replace(self, names: list[str]) -> None: ...


class InventoryUnitOfWork(ABC):
    vms: AssetRepository
    hardware: AssetRepository
    licenses: AssetRepository
    domains: AssetRepository
    assignments: AssignmentRepository
    expiry: ExpiryQuery
    analytics: AnalyticsQuery
    os_options: VmOsOptionRepository

    async def __aenter__(self) -> "InventoryUnitOfWork":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None
