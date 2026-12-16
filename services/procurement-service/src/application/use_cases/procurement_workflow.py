"""PR/PO lifecycle: create, edit drafts, approve/order/receive, upload quotes, convert to assets."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from common_errors import BadRequestError, ConflictError, InvalidStateTransitionError, NotFoundError

from ...domain.entities.procurement_record import LineItem, ProcurementRecord, ProcurementRuleViolation
from ...domain.repositories.interfaces import ProcurementUnitOfWork
from ...domain.value_objects.procurement_status import ProcurementStatus
from ..services.ports import InventoryGateway, ProcurementEffects, QuoteStorage
from ..services.upload_policy import display_name, safe_stored_name, sniff


class ProcurementWorkflow:
    def __init__(self, uow_factory: Callable[[uuid.UUID], ProcurementUnitOfWork], inventory: InventoryGateway,
                 storage: QuoteStorage, effects: ProcurementEffects, max_upload_bytes: int):
        self.uow_factory = uow_factory
        self.inventory = inventory
        self.storage = storage
        self.effects = effects
        self.max_upload_bytes = max_upload_bytes

    async def _after_change(self, tenant_id: uuid.UUID, record: ProcurementRecord) -> None:
        async with self.uow_factory(tenant_id) as uow:
            counts = await uow.records.count_open()
        await self.effects.record_changed(record, counts)

    async def _load(self, uow: ProcurementUnitOfWork, record_id: uuid.UUID) -> ProcurementRecord:
        record = await uow.records.get(record_id, for_update=True)
        if record is None:
            raise NotFoundError("Procurement record not found")
        return record

    async def list(self, tenant_id: uuid.UUID, offset: int, limit: int,
                   filters: dict[str, Any]) -> tuple[list[ProcurementRecord], int]:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.records.list(offset, limit, {k: v for k, v in filters.items() if v is not None})

    async def get(self, tenant_id: uuid.UUID, record_id: uuid.UUID) -> ProcurementRecord:
        async with self.uow_factory(tenant_id) as uow:
            record = await uow.records.get(record_id)
        if record is None:
            raise NotFoundError("Procurement record not found")
        return record

    async def create(self, tenant_id: uuid.UUID, data: dict[str, Any], actor: uuid.UUID) -> ProcurementRecord:
        status = data.pop("status", ProcurementStatus.DRAFT.value)
        try:
            record = ProcurementRecord(tenant_id=tenant_id, created_by=actor,
                                       line_items=[LineItem.from_dict(li) for li in data.pop("line_items")], **data)
            if status != ProcurementStatus.DRAFT:
                record.transition(status, actor, "created pre-approved")
        except ProcurementRuleViolation as exc:
            raise BadRequestError(str(exc)) from exc
        async with self.uow_factory(tenant_id) as uow:
            if await uow.records.reference_exists(record.reference_number):
                raise ConflictError(f"reference_number '{record.reference_number}' already exists")
            await uow.records.add(record)
        await self._after_change(tenant_id, record)
        return record

    async def edit(self, tenant_id: uuid.UUID, record_id: uuid.UUID, changes: dict[str, Any]) -> ProcurementRecord:
        if "line_items" in changes:
            changes["line_items"] = [LineItem.from_dict(li) for li in changes["line_items"]]
        async with self.uow_factory(tenant_id) as uow:
            record = await self._load(uow, record_id)
            try:
                record.edit(changes)
            except ProcurementRuleViolation as exc:
                raise InvalidStateTransitionError(str(exc)) from exc
            await uow.records.update(record)
        await self._after_change(tenant_id, record)
        return record

    async def transition(self, tenant_id: uuid.UUID, record_id: uuid.UUID, status: str, actor: uuid.UUID,
                         note: str | None) -> ProcurementRecord:
        async with self.uow_factory(tenant_id) as uow:
            record = await self._load(uow, record_id)
            try:
                record.transition(status, actor, note)
            except ProcurementRuleViolation as exc:
                raise InvalidStateTransitionError(str(exc)) from exc
            await uow.records.update(record)
        await self._after_change(tenant_id, record)
        return record

    async def upload_quote(self, tenant_id: uuid.UUID, record_id: uuid.UUID, filename: str | None,
                           data: bytes, actor: uuid.UUID) -> dict[str, Any]:
        if not data:
            raise BadRequestError("Uploaded file is empty")
        if len(data) > self.max_upload_bytes:
            raise BadRequestError(f"File exceeds {self.max_upload_bytes} bytes")
        content_type, ext = sniff(data)
        meta = {"file_id": str(uuid.uuid4()), "original_name": display_name(filename),
                "stored_name": safe_stored_name(ext), "content_type": content_type, "size_bytes": len(data),
                "uploaded_by": str(actor), "uploaded_at": datetime.now(timezone.utc).isoformat()}
        async with self.uow_factory(tenant_id) as uow:
            record = await self._load(uow, record_id)
            try:
                record.attach_quote(meta)
            except ProcurementRuleViolation as exc:
                raise InvalidStateTransitionError(str(exc)) from exc
            await self.storage.save(tenant_id, record_id, meta["stored_name"], data)
            await uow.records.update(record)
        return meta

    async def quote_file(self, tenant_id: uuid.UUID, record_id: uuid.UUID, file_id: str) -> tuple[Path, dict]:
        record = await self.get(tenant_id, record_id)
        meta = next((f for f in record.quote_files if f["file_id"] == file_id), None)
        if meta is None:
            raise NotFoundError("Quote file not found")
        return await self.storage.path_for(tenant_id, record_id, meta["stored_name"]), meta

    async def convert_to_assets(self, tenant_id: uuid.UUID, record_id: uuid.UUID, serial_numbers: list[str] | None,
                                asset_tag_prefix: str) -> tuple[ProcurementRecord, int]:
        async with self.uow_factory(tenant_id) as uow:
            record = await self._load(uow, record_id)
            try:
                record.ensure_convertible()
            except ProcurementRuleViolation as exc:
                raise InvalidStateTransitionError(str(exc)) from exc
            units = record.asset_units()
            if serial_numbers is not None and len(serial_numbers) != len(units):
                raise BadRequestError(f"Expected {len(units)} serial numbers, got {len(serial_numbers)}")
            if serial_numbers is not None and len(set(serial_numbers)) != len(serial_numbers):
                raise BadRequestError("serial_numbers must be unique")
            items = []
            for idx, unit in enumerate(units):
                serial = serial_numbers[idx] if serial_numbers else None
                suffix = serial or f"{record.reference_number}-{idx + 1:03d}"
                items.append({"asset_tag": f"{asset_tag_prefix}{suffix}", "category": unit.item_category,
                              "manufacturer": unit.manufacturer, "model": unit.model, "serial_number": serial,
                              "specs": {"unit_price": str(unit.unit_price), "currency": record.currency}})
            # The inventory call is idempotent on asset_tag, so a retry after a crash is safe.
            asset_ids = await self.inventory.provision_hardware(tenant_id, record.pr_po_id, items)
            record.mark_converted(asset_ids)
            await uow.records.update(record)
        await self._after_change(tenant_id, record)
        return record, len(asset_ids)
