from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Protocol

from app.models.procurement_record import Person, Requisition


class InventoryGateway(Protocol):
    async def provision_hardware(self, tenant_id: uuid.UUID, po_id: uuid.UUID,
                                 items: list[dict[str, Any]]) -> list[str]: ...


class PeopleDirectory(Protocol):
    """Active users of a tenant (Identity Service), for the PR/PO "raised by" fields."""

    async def list_people(self, tenant_id: uuid.UUID, q: str | None) -> list[Person]: ...

    async def get_person(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> Person | None: ...


class QuoteStorage(Protocol):
    async def save(self, tenant_id: uuid.UUID, record_id: uuid.UUID, stored_name: str, data: bytes) -> None: ...

    async def path_for(self, tenant_id: uuid.UUID, record_id: uuid.UUID, stored_name: str) -> Path: ...


class ProcurementEffects(Protocol):
    async def record_changed(self, record: Requisition, open_counts: dict[str, int]) -> None: ...
