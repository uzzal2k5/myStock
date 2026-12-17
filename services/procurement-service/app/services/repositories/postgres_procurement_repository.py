from __future__ import annotations

import uuid
from dataclasses import fields
from typing import Any

from platform_logger import request_context
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db.procurement_models import AuditModel, ItemModel, PurchaseOrderModel, RequisitionModel
from app.models.procurement_record import Item, PurchaseOrder, Requisition
from app.models.procurement_status import PO_OPEN, PR_OPEN, PoStatus
from app.services.repositories.interfaces import AuditRepository, RequisitionRepository

_PR_FIELDS = [f.name for f in fields(Requisition) if f.name not in ("items", "po", "quote_files")]
_PO_FIELDS = [f.name for f in fields(PurchaseOrder) if f.name != "converted_asset_ids"]
_ITEM_FIELDS = [f.name for f in fields(Item)]


def _po(row: PurchaseOrderModel) -> PurchaseOrder:
    return PurchaseOrder(**{f: getattr(row, f) for f in _PO_FIELDS},
                         converted_asset_ids=list(row.converted_asset_ids or []))


def _item(row: ItemModel) -> Item:
    return Item(**{f: getattr(row, f) for f in _ITEM_FIELDS})


def _req(row: RequisitionModel, po: PurchaseOrderModel | None, items: list[ItemModel]) -> Requisition:
    return Requisition(**{f: getattr(row, f) for f in _PR_FIELDS}, quote_files=list(row.quote_files or []),
                       po=_po(po) if po else None, items=[_item(i) for i in sorted(items, key=lambda i: i.line_no)])


class PostgresRequisitionRepository(RequisitionRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    async def add(self, req: Requisition) -> None:
        row = RequisitionModel(tenant_id=req.tenant_id, pr_id=req.pr_id)
        self._apply_pr(row, req)
        self.s.add(row)
        await self.s.flush()
        for item in req.items:
            self.s.add(self._new_item(item))
        await self.s.flush()

    async def get(self, pr_id: uuid.UUID, *, for_update: bool = False) -> Requisition | None:
        stmt = select(RequisitionModel).where(RequisitionModel.tenant_id == self.t, RequisitionModel.pr_id == pr_id)
        row = await self.s.scalar(stmt.with_for_update() if for_update else stmt)
        if row is None:
            return None
        po = await self.s.scalar(select(PurchaseOrderModel).where(PurchaseOrderModel.tenant_id == self.t,
                                                                  PurchaseOrderModel.pr_id == pr_id))
        items = list(await self.s.scalars(select(ItemModel).where(ItemModel.tenant_id == self.t,
                                                                  ItemModel.pr_id == pr_id)))
        return _req(row, po, items)

    async def save(self, req: Requisition) -> None:
        row = await self.s.scalar(select(RequisitionModel).where(RequisitionModel.tenant_id == self.t,
                                                                 RequisitionModel.pr_id == req.pr_id))
        self._apply_pr(row, req)
        await self.s.flush()
        if req.po is not None:
            po_row = await self.s.scalar(select(PurchaseOrderModel).where(PurchaseOrderModel.tenant_id == self.t,
                                                                          PurchaseOrderModel.po_id == req.po.po_id))
            if po_row is None:
                po_row = PurchaseOrderModel(tenant_id=self.t, po_id=req.po.po_id)
                self.s.add(po_row)
            for f in _PO_FIELDS:
                setattr(po_row, f, getattr(req.po, f))
            po_row.converted_asset_ids = list(req.po.converted_asset_ids)
            po_row.pr_date = req.pr_date
        existing = {r.item_id: r for r in await self.s.scalars(
            select(ItemModel).where(ItemModel.tenant_id == self.t, ItemModel.pr_id == req.pr_id))}
        for item in req.items:
            item_row = existing.get(item.item_id)
            if item_row is None:
                self.s.add(self._new_item(item))
            else:
                for f in _ITEM_FIELDS:
                    setattr(item_row, f, getattr(item, f))
        await self.s.flush()

    @staticmethod
    def _apply_pr(row: RequisitionModel, req: Requisition) -> None:
        for f in _PR_FIELDS:
            setattr(row, f, getattr(req, f))
        row.quote_files = list(req.quote_files)  # fresh list so the JSONB change is persisted

    @staticmethod
    def _new_item(item: Item) -> ItemModel:
        return ItemModel(**{f: getattr(item, f) for f in _ITEM_FIELDS})

    async def pr_number_exists(self, pr_number: str, exclude: uuid.UUID | None = None) -> bool:
        stmt = select(func.count()).select_from(RequisitionModel).where(
            RequisitionModel.tenant_id == self.t, func.lower(RequisitionModel.pr_number) == pr_number.lower())
        if exclude:
            stmt = stmt.where(RequisitionModel.pr_id != exclude)
        return bool(await self.s.scalar(stmt))

    async def po_number_exists(self, po_number: str, exclude: uuid.UUID | None = None) -> bool:
        stmt = select(func.count()).select_from(PurchaseOrderModel).where(
            PurchaseOrderModel.tenant_id == self.t, func.lower(PurchaseOrderModel.po_number) == po_number.lower())
        if exclude:
            stmt = stmt.where(PurchaseOrderModel.po_id != exclude)
        return bool(await self.s.scalar(stmt))

    async def list(self, offset: int, limit: int, filters: dict[str, Any], *,
                   with_items: bool = False) -> tuple[list[Requisition], int]:
        R, P = RequisitionModel, PurchaseOrderModel
        stmt = (select(R, P).outerjoin(P, (P.tenant_id == R.tenant_id) & (P.pr_id == R.pr_id))
                .where(R.tenant_id == self.t))
        if q := filters.get("q"):
            like = f"%{q}%"
            stmt = stmt.where(or_(R.pr_number.ilike(like), R.subject.ilike(like), R.vendor_name.ilike(like),
                                  P.po_number.ilike(like), P.vendor_name.ilike(like)))
        if filters.get("pr_status"):
            stmt = stmt.where(R.status == filters["pr_status"])
        if po_status := filters.get("po_status"):
            stmt = stmt.where(P.po_id.is_(None) if po_status == "none" else P.status == po_status)
        if filters.get("date_from"):
            stmt = stmt.where(R.pr_date >= filters["date_from"])
        if filters.get("date_to"):
            stmt = stmt.where(R.pr_date <= filters["date_to"])
        if filters.get("ids"):
            stmt = stmt.where(R.pr_id.in_(filters["ids"]))
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (await self.s.execute(stmt.order_by(R.pr_date.desc(), R.created_at.desc())
                                     .offset(offset).limit(limit))).all()
        items: dict[uuid.UUID, list[ItemModel]] = {}
        if with_items and rows:
            for it in await self.s.scalars(select(ItemModel).where(
                    ItemModel.tenant_id == self.t, ItemModel.pr_id.in_([r[0].pr_id for r in rows]))):
                items.setdefault(it.pr_id, []).append(it)
        return [_req(r, p, items.get(r.pr_id, [])) for r, p in rows], int(total or 0)

    async def status_counts(self) -> dict[str, Any]:
        R, P = RequisitionModel, PurchaseOrderModel
        pr = dict((await self.s.execute(select(R.status, func.count()).where(R.tenant_id == self.t)
                                        .group_by(R.status))).all())
        po = dict((await self.s.execute(select(P.status, func.count()).where(P.tenant_id == self.t)
                                        .group_by(P.status))).all())
        return {
            "pr": {k: int(v) for k, v in pr.items()},
            "po": {k: int(v) for k, v in po.items()},
            "open_prs": sum(int(v) for k, v in pr.items() if k in {s.value for s in PR_OPEN}),
            "open_pos": sum(int(v) for k, v in po.items() if k in {s.value for s in PO_OPEN}),
            "completed_pos": int(po.get(PoStatus.COMPLETED.value, 0)),
        }


class PostgresAuditRepository(AuditRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    async def add(self, entry: dict[str, Any]) -> None:
        self.s.add(AuditModel(tenant_id=self.t, audit_id=uuid.uuid4(), **{**request_context(), **entry}))
        await self.s.flush()

    async def list(self, pr_id: uuid.UUID | None, offset: int, limit: int) -> tuple[list[dict[str, Any]], int]:
        stmt = select(AuditModel).where(AuditModel.tenant_id == self.t)
        if pr_id is not None:
            stmt = stmt.where(AuditModel.pr_id == pr_id)
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self.s.scalars(stmt.order_by(AuditModel.created_at.desc()).offset(offset).limit(limit))
        cols = [c.key for c in AuditModel.__table__.columns]
        return [{c: getattr(r, c) for c in cols} for r in rows], int(total or 0)
