from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ....domain.entities.procurement_record import LineItem, ProcurementRecord
from ....domain.repositories.interfaces import ProcurementRepository
from ....domain.value_objects.procurement_status import OPEN_STATUSES
from ..models.procurement_models import ProcurementRecordModel as M

_FIELDS = ("record_type", "reference_number", "vendor_name", "currency", "status", "quote_files",
           "status_history", "notes", "created_by", "converted_at", "converted_asset_ids", "created_at",
           "updated_at")


def _entity(row: M) -> ProcurementRecord:
    return ProcurementRecord(tenant_id=row.tenant_id, pr_po_id=row.pr_po_id,
                             line_items=[LineItem.from_dict(li) for li in row.line_items],
                             **{f: getattr(row, f) for f in _FIELDS})


def _apply(row: M, rec: ProcurementRecord) -> None:
    for f in _FIELDS:
        setattr(row, f, getattr(rec, f))
    row.line_items = [li.as_dict() for li in rec.line_items]
    row.total_amount = rec.total_amount
    # JSONB lists are mutated in place by the entity: hand SQLAlchemy fresh copies so changes persist.
    row.quote_files = list(rec.quote_files)
    row.status_history = list(rec.status_history)
    row.converted_asset_ids = list(rec.converted_asset_ids)


class PostgresProcurementRepository(ProcurementRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    def _base(self):
        return select(M).where(M.tenant_id == self.t)

    async def add(self, record: ProcurementRecord) -> None:
        row = M(tenant_id=record.tenant_id, pr_po_id=record.pr_po_id)
        _apply(row, record)
        self.s.add(row)
        await self.s.flush()

    async def get(self, pr_po_id: uuid.UUID, *, for_update: bool = False) -> ProcurementRecord | None:
        stmt = self._base().where(M.pr_po_id == pr_po_id)
        row = await self.s.scalar(stmt.with_for_update() if for_update else stmt)
        return _entity(row) if row else None

    async def update(self, record: ProcurementRecord) -> None:
        row = await self.s.scalar(self._base().where(M.pr_po_id == record.pr_po_id))
        _apply(row, record)
        await self.s.flush()

    async def reference_exists(self, reference_number: str) -> bool:
        return bool(await self.s.scalar(select(func.count()).select_from(M).where(
            M.tenant_id == self.t, M.reference_number == reference_number)))

    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[ProcurementRecord], int]:
        stmt = self._base()
        if q := filters.pop("q", None):
            stmt = stmt.where(or_(M.reference_number.ilike(f"%{q}%"), M.vendor_name.ilike(f"%{q}%")))
        for key, value in filters.items():
            stmt = stmt.where(getattr(M, key) == value)
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self.s.scalars(stmt.order_by(M.created_at.desc()).offset(offset).limit(limit))
        return [_entity(r) for r in rows], int(total or 0)

    async def count_open(self) -> dict[str, int]:
        rows = await self.s.execute(
            select(M.record_type, func.count()).where(M.tenant_id == self.t,
                                                      M.status.in_([s.value for s in OPEN_STATUSES]))
            .group_by(M.record_type))
        counts = {k: int(v) for k, v in rows.all()}
        return {"open_prs": counts.get("PR", 0), "open_pos": counts.get("PO", 0)}
