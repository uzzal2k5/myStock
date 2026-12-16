from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Protocol

from ...domain.entities.procurement_record import ProcurementRecord


class InventoryGateway(Protocol):
    async def provision_hardware(self, tenant_id: uuid.UUID, po_id: uuid.UUID,
                                 items: list[dict[str, Any]]) -> list[str]: ...


class QuoteStorage(Protocol):
    async def save(self, tenant_id: uuid.UUID, record_id: uuid.UUID, stored_name: str, data: bytes) -> None: ...

    async def path_for(self, tenant_id: uuid.UUID, record_id: uuid.UUID, stored_name: str) -> Path: ...


class ProcurementEffects(Protocol):
    async def record_changed(self, record: ProcurementRecord, open_counts: dict[str, int]) -> None: ...
