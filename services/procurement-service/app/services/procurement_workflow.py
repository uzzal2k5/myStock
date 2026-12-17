"""PR/PO use cases: requisitions, their purchase order, items, status workflow, quotes, audit.

Every change is written together with its audit entry in one transaction, so the audit trail can
never miss a change that was committed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from common_errors import (
    BadRequestError,
    ConflictError,
    InvalidStateTransitionError,
    NotFoundError,
    PermissionDeniedError,
)
from tenant_auth import has_permission

from app.models.procurement_record import (
    Item,
    Person,
    ProcurementRuleViolation,
    PurchaseOrder,
    Requisition,
)
from app.models.procurement_status import PoStatus, PrStatus
from app.services.ports import InventoryGateway, PeopleDirectory, ProcurementEffects, QuoteStorage
from app.services.repositories.interfaces import ProcurementUnitOfWork
from app.services.upload_policy import display_name, safe_stored_name, sniff

NOTE_REQUIRED = {PrStatus.REJECTED.value, PrStatus.CANCELLED.value}


@dataclass(frozen=True)
class Actor:
    user_id: uuid.UUID
    email: str | None
    permissions: frozenset[str]

    def can(self, action: str) -> bool:
        return has_permission(self.permissions, "procurement", action)

    @property
    def can_assign(self) -> bool:
        """May name someone else as the person who raised a PR/PO."""
        return self.can("review") or self.can("approve") or "tenant:admin" in self.permissions


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ProcurementWorkflow:
    def __init__(self, uow_factory: Callable[[uuid.UUID], ProcurementUnitOfWork], inventory: InventoryGateway,
                 people: PeopleDirectory, storage: QuoteStorage, effects: ProcurementEffects, max_upload_bytes: int):
        self.uow_factory = uow_factory
        self.inventory = inventory
        self.people = people
        self.storage = storage
        self.effects = effects
        self.max_upload_bytes = max_upload_bytes

    # ---- helpers -------------------------------------------------------------------------------
    async def _after_change(self, tenant_id: uuid.UUID, record: Requisition) -> None:
        async with self.uow_factory(tenant_id) as uow:
            counts = await uow.requisitions.status_counts()
        await self.effects.record_changed(record, {"open_prs": counts["open_prs"], "open_pos": counts["open_pos"]})

    async def _load(self, uow: ProcurementUnitOfWork, pr_id: uuid.UUID) -> Requisition:
        record = await uow.requisitions.get(pr_id, for_update=True)
        if record is None:
            raise NotFoundError("Purchase requisition not found")
        return record

    @staticmethod
    async def _audit(uow: ProcurementUnitOfWork, actor: Actor, action: str, record: Requisition | None,
                     target_type: str, target_id: str | None, details: dict[str, Any]) -> None:
        await uow.audit.add({"pr_id": record.pr_id if record else None, "action": action, "target_type": target_type,
                             "target_id": target_id, "actor_id": actor.user_id, "actor_email": actor.email,
                             "details": details, "created_at": _now()})

    async def _raised_by(self, tenant_id: uuid.UUID, actor: Actor, user_id: uuid.UUID | None) -> Person:
        """Default to the signed-in user; naming someone else needs procurement review/approve rights."""
        if user_id is None or user_id == actor.user_id:
            try:
                me = await self.people.get_person(tenant_id, actor.user_id)
            except Exception:  # the directory is only used for the display name here
                me = None
            return Person(actor.user_id, (me.name if me else None) or actor.email)
        if not actor.can_assign:
            raise PermissionDeniedError(
                "Access denied: naming another person as 'raised by' requires 'procurement:review' or "
                "'procurement:approve'")
        person = await self.people.get_person(tenant_id, user_id)
        if person is None:
            raise BadRequestError("The selected person is not an active user of this organisation")
        return person

    @staticmethod
    def _rule(exc: ProcurementRuleViolation) -> InvalidStateTransitionError:
        return InvalidStateTransitionError(str(exc))

    # ---- queries -------------------------------------------------------------------------------
    async def list(self, tenant_id: uuid.UUID, offset: int, limit: int, filters: dict[str, Any], *,
                   with_items: bool = False) -> tuple[list[Requisition], int]:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.requisitions.list(offset, limit, {k: v for k, v in filters.items() if v},
                                               with_items=with_items)

    async def get(self, tenant_id: uuid.UUID, pr_id: uuid.UUID) -> Requisition:
        async with self.uow_factory(tenant_id) as uow:
            record = await uow.requisitions.get(pr_id)
        if record is None:
            raise NotFoundError("Purchase requisition not found")
        return record

    async def summary(self, tenant_id: uuid.UUID) -> dict[str, Any]:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.requisitions.status_counts()

    async def audit_log(self, tenant_id: uuid.UUID, pr_id: uuid.UUID | None, offset: int,
                        limit: int) -> tuple[list[dict[str, Any]], int]:
        async with self.uow_factory(tenant_id) as uow:
            if pr_id is not None and await uow.requisitions.get(pr_id) is None:
                raise NotFoundError("Purchase requisition not found")
            return await uow.audit.list(pr_id, offset, limit)

    async def list_people(self, tenant_id: uuid.UUID, q: str | None) -> list[Person]:
        return await self.people.list_people(tenant_id, q)

    async def record_export(self, tenant_id: uuid.UUID, actor: Actor, kind: str, fmt: str, count: int,
                            record: Requisition | None = None) -> None:
        async with self.uow_factory(tenant_id) as uow:
            await self._audit(uow, actor, "report.exported", record, "report", f"{kind}.{fmt}",
                              {"report": kind, "format": fmt, "records": count,
                               **({"pr_number": record.pr_number} if record else {})})

    # ---- purchase requisitions -----------------------------------------------------------------
    async def create_pr(self, tenant_id: uuid.UUID, data: dict[str, Any], actor: Actor) -> Requisition:
        person = await self._raised_by(tenant_id, actor, data.pop("raised_by_id", None))
        items = data.pop("items", None) or []
        submit = data.pop("submit", False)
        record = Requisition(tenant_id=tenant_id, created_by=actor.user_id, raised_by_id=person.user_id,
                             raised_by_name=person.name, **data)
        try:
            for item in items:
                record.add_item(item)
            if submit:
                record.transition(PrStatus.SUBMITTED)
        except ProcurementRuleViolation as exc:
            raise BadRequestError(str(exc)) from exc
        async with self.uow_factory(tenant_id) as uow:
            if await uow.requisitions.pr_number_exists(record.pr_number):
                raise ConflictError(f"PR number '{record.pr_number}' already exists")
            await uow.requisitions.add(record)
            await self._audit(uow, actor, "pr.created", record, "pr", record.pr_number, {
                "pr_number": record.pr_number, "subject": record.subject, "pr_date": record.pr_date.isoformat(),
                "raised_by": record.raised_by_name, "status": record.status, "items": len(record.items)})
        await self._after_change(tenant_id, record)
        return record

    async def update_pr(self, tenant_id: uuid.UUID, pr_id: uuid.UUID, changes: dict[str, Any],
                        actor: Actor) -> Requisition:
        async with self.uow_factory(tenant_id) as uow:
            record = await self._load(uow, pr_id)
            if "raised_by_id" in changes:
                person = await self._raised_by(tenant_id, actor, changes.pop("raised_by_id"))
                if person.user_id != record.raised_by_id:
                    changes.update(raised_by_id=person.user_id, raised_by_name=person.name)
            if "pr_number" in changes and await uow.requisitions.pr_number_exists(changes["pr_number"], pr_id):
                raise ConflictError(f"PR number '{changes['pr_number']}' already exists")
            if "pr_date" in changes and record.po is not None and changes["pr_date"] > record.po.po_date:
                raise InvalidStateTransitionError("The PR date cannot be later than its PO date")
            try:
                diff = record.edit(changes)
            except ProcurementRuleViolation as exc:
                raise self._rule(exc) from exc
            if diff:
                await uow.requisitions.save(record)
                await self._audit(uow, actor, "pr.updated", record, "pr", record.pr_number,
                                  {"pr_number": record.pr_number, "changes": diff})
        await self._after_change(tenant_id, record)
        return record

    async def change_pr_status(self, tenant_id: uuid.UUID, pr_id: uuid.UUID, status: str, note: str | None,
                               actor: Actor) -> Requisition:
        async with self.uow_factory(tenant_id) as uow:
            record = await self._load(uow, pr_id)
            needed = Requisition.transition_permission("pr", record.status, status)
            if needed and not actor.can(needed):
                raise PermissionDeniedError(f"Access denied: this status change requires 'procurement:{needed}'")
            if status in NOTE_REQUIRED and not note:
                raise BadRequestError("Give a reason when rejecting or cancelling")
            try:
                frm, to = record.transition(status)
            except ProcurementRuleViolation as exc:
                raise self._rule(exc) from exc
            await uow.requisitions.save(record)
            await self._audit(uow, actor, "pr.status_changed", record, "pr", record.pr_number, {
                "pr_number": record.pr_number, "changes": {"status": {"from": frm, "to": to}}, "note": note})
        await self._after_change(tenant_id, record)
        return record

    # ---- purchase order ------------------------------------------------------------------------
    async def create_po(self, tenant_id: uuid.UUID, pr_id: uuid.UUID, data: dict[str, Any],
                        actor: Actor) -> Requisition:
        person = await self._raised_by(tenant_id, actor, data.pop("raised_by_id", None))
        async with self.uow_factory(tenant_id) as uow:
            record = await self._load(uow, pr_id)
            if await uow.requisitions.po_number_exists(data["po_number"]):
                raise ConflictError(f"PO number '{data['po_number']}' already exists")
            po = PurchaseOrder(tenant_id=tenant_id, pr_id=pr_id, created_by=actor.user_id,
                               raised_by_id=person.user_id, raised_by_name=person.name, **data)
            if po.currency is None:
                po.currency = record.currency
            try:
                record.raise_po(po)
            except ProcurementRuleViolation as exc:
                raise self._rule(exc) from exc
            await uow.requisitions.save(record)
            await self._audit(uow, actor, "po.created", record, "po", po.po_number, {
                "pr_number": record.pr_number, "po_number": po.po_number, "po_date": po.po_date.isoformat(),
                "vendor_name": po.vendor_name, "raised_by": po.raised_by_name})
        await self._after_change(tenant_id, record)
        return record

    async def update_po(self, tenant_id: uuid.UUID, pr_id: uuid.UUID, changes: dict[str, Any],
                        actor: Actor) -> Requisition:
        async with self.uow_factory(tenant_id) as uow:
            record = await self._load(uow, pr_id)
            if record.po is None:
                raise NotFoundError("This PR has no purchase order yet")
            if "raised_by_id" in changes:
                person = await self._raised_by(tenant_id, actor, changes.pop("raised_by_id"))
                if person.user_id != record.po.raised_by_id:
                    changes.update(raised_by_id=person.user_id, raised_by_name=person.name)
            if "po_number" in changes and await uow.requisitions.po_number_exists(changes["po_number"],
                                                                                   record.po.po_id):
                raise ConflictError(f"PO number '{changes['po_number']}' already exists")
            try:
                diff = record.edit_po(changes)
            except ProcurementRuleViolation as exc:
                raise self._rule(exc) from exc
            if diff:
                await uow.requisitions.save(record)
                await self._audit(uow, actor, "po.updated", record, "po", record.po.po_number,
                                  {"pr_number": record.pr_number, "po_number": record.po.po_number, "changes": diff})
        await self._after_change(tenant_id, record)
        return record

    async def change_po_status(self, tenant_id: uuid.UUID, pr_id: uuid.UUID, status: str, note: str | None,
                               actor: Actor) -> Requisition:
        async with self.uow_factory(tenant_id) as uow:
            record = await self._load(uow, pr_id)
            if record.po is None:
                raise NotFoundError("This PR has no purchase order yet")
            needed = Requisition.transition_permission("po", record.po.status, status)
            if needed and not actor.can(needed):
                raise PermissionDeniedError(f"Access denied: this status change requires 'procurement:{needed}'")
            if status == PoStatus.CANCELLED and not note:
                raise BadRequestError("Give a reason when cancelling")
            try:
                frm, to, items = record.transition_po(status)
            except ProcurementRuleViolation as exc:
                raise self._rule(exc) from exc
            await uow.requisitions.save(record)
            await self._audit(uow, actor, "po.status_changed", record, "po", record.po.po_number, {
                "pr_number": record.pr_number, "po_number": record.po.po_number,
                "changes": {"status": {"from": frm, "to": to}}, "note": note,
                **({"items_updated": [i.line_no for i in items]} if items else {})})
        await self._after_change(tenant_id, record)
        return record

    # ---- items ---------------------------------------------------------------------------------
    async def add_item(self, tenant_id: uuid.UUID, pr_id: uuid.UUID, data: dict[str, Any],
                       actor: Actor) -> tuple[Requisition, Item]:
        async with self.uow_factory(tenant_id) as uow:
            record = await self._load(uow, pr_id)
            try:
                item = record.add_item(data)
            except ProcurementRuleViolation as exc:
                raise self._rule(exc) from exc
            await uow.requisitions.save(record)
            await self._audit(uow, actor, "item.added", record, "item", str(item.item_id), {
                "pr_number": record.pr_number, "line_no": item.line_no, "description": item.description,
                "quantity": item.quantity})
        await self._after_change(tenant_id, record)
        return record, item

    async def update_item(self, tenant_id: uuid.UUID, pr_id: uuid.UUID, item_id: uuid.UUID,
                          changes: dict[str, Any], actor: Actor) -> tuple[Requisition, Item]:
        async with self.uow_factory(tenant_id) as uow:
            record = await self._load(uow, pr_id)
            try:
                item, diff = record.edit_item(item_id, changes)
            except LookupError as exc:
                raise NotFoundError("Item not found") from exc
            except ProcurementRuleViolation as exc:
                raise self._rule(exc) from exc
            if diff:
                await uow.requisitions.save(record)
                action = "item.status_changed" if "status" in diff else "item.updated"
                await self._audit(uow, actor, action, record, "item", str(item.item_id), {
                    "pr_number": record.pr_number, "line_no": item.line_no, "description": item.description,
                    "changes": diff})
        return record, item

    # ---- quotes and asset conversion -----------------------------------------------------------
    async def upload_quote(self, tenant_id: uuid.UUID, pr_id: uuid.UUID, filename: str | None,
                           data: bytes, actor: Actor) -> dict[str, Any]:
        if not data:
            raise BadRequestError("Uploaded file is empty")
        if len(data) > self.max_upload_bytes:
            raise BadRequestError(f"File exceeds {self.max_upload_bytes} bytes")
        content_type, ext = sniff(data)
        meta = {"file_id": str(uuid.uuid4()), "original_name": display_name(filename),
                "stored_name": safe_stored_name(ext), "content_type": content_type, "size_bytes": len(data),
                "uploaded_by": str(actor.user_id), "uploaded_at": _now().isoformat()}
        async with self.uow_factory(tenant_id) as uow:
            record = await self._load(uow, pr_id)
            try:
                record.attach_quote(meta)
            except ProcurementRuleViolation as exc:
                raise self._rule(exc) from exc
            await self.storage.save(tenant_id, pr_id, meta["stored_name"], data)
            await uow.requisitions.save(record)
            await self._audit(uow, actor, "quote.uploaded", record, "pr", record.pr_number, {
                "pr_number": record.pr_number, "file": meta["original_name"], "size_bytes": len(data)})
        return meta

    async def quote_file(self, tenant_id: uuid.UUID, pr_id: uuid.UUID, file_id: str) -> tuple[Path, dict]:
        record = await self.get(tenant_id, pr_id)
        meta = next((f for f in record.quote_files if f["file_id"] == file_id), None)
        if meta is None:
            raise NotFoundError("Quote file not found")
        return await self.storage.path_for(tenant_id, pr_id, meta["stored_name"]), meta

    async def convert_to_assets(self, tenant_id: uuid.UUID, pr_id: uuid.UUID, serial_numbers: list[str] | None,
                                asset_tag_prefix: str, actor: Actor) -> tuple[Requisition, int]:
        async with self.uow_factory(tenant_id) as uow:
            record = await self._load(uow, pr_id)
            try:
                po = record.ensure_convertible()
            except ProcurementRuleViolation as exc:
                raise self._rule(exc) from exc
            units = record.asset_units()
            if serial_numbers is not None and len(serial_numbers) != len(units):
                raise BadRequestError(f"Expected {len(units)} serial numbers, got {len(serial_numbers)}")
            if serial_numbers is not None and len(set(serial_numbers)) != len(serial_numbers):
                raise BadRequestError("serial_numbers must be unique")
            items = []
            for idx, unit in enumerate(units):
                serial = serial_numbers[idx] if serial_numbers else None
                suffix = serial or f"{po.po_number}-{idx + 1:03d}"
                specs = {"po_number": po.po_number, "pr_number": record.pr_number}
                if unit.unit_price is not None:
                    specs.update(unit_price=str(unit.unit_price), currency=unit.currency or po.currency)
                items.append({"asset_tag": f"{asset_tag_prefix}{suffix}", "category": unit.item_category,
                              "manufacturer": unit.manufacturer, "model": unit.model or unit.description[:255],
                              "serial_number": serial, "specs": specs})
            # The inventory call is idempotent on asset_tag, so a retry after a crash is safe.
            asset_ids = await self.inventory.provision_hardware(tenant_id, po.po_id, items)
            record.mark_converted(asset_ids)
            await uow.requisitions.save(record)
            await self._audit(uow, actor, "po.converted", record, "po", po.po_number, {
                "pr_number": record.pr_number, "po_number": po.po_number, "assets_created": len(asset_ids)})
        await self._after_change(tenant_id, record)
        return record, len(asset_ids)
