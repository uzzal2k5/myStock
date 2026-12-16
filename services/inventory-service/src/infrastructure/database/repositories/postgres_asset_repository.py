"""Generic SQLAlchemy repository mapping dataclass entities <-> ORM rows by field name."""

from __future__ import annotations

import dataclasses
import uuid
from datetime import date
from typing import Any, Generic, TypeVar

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ....domain.entities.assets import (
    Asset,
    DomainCertificate,
    ExpiringItem,
    HardwareAssignment,
)
from ....domain.repositories.interfaces import AssetRepository, AssignmentRepository, ExpiryQuery
from ..models.inventory_models import (
    DomainCertificateModel,
    HardwareAssetModel,
    HardwareAssignmentModel,
    LicenseSubscriptionModel,
)

A = TypeVar("A", bound=Asset)
RENAMES = {"metadata": "metadata_"}


def to_model(entity: Any, model_cls: type) -> Any:
    return model_cls(**{RENAMES.get(f.name, f.name): getattr(entity, f.name) for f in dataclasses.fields(entity)})


def to_entity(row: Any, entity_cls: type) -> Any:
    return entity_cls(**{f.name: getattr(row, RENAMES.get(f.name, f.name)) for f in dataclasses.fields(entity_cls)})


class PostgresAssetRepository(AssetRepository[A], Generic[A]):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID, model_cls: type, entity_cls: type[A],
                 search_columns: tuple[str, ...]):
        self.s = session
        self.tenant_id = tenant_id
        self.model = model_cls
        self.entity_cls = entity_cls
        self.id_col = getattr(model_cls, entity_cls.ID_FIELD)
        self.search_columns = search_columns

    def _base(self):
        return select(self.model).where(self.model.tenant_id == self.tenant_id)

    async def add(self, asset: A) -> None:
        self.s.add(to_model(asset, self.model))
        await self.s.flush()

    async def get(self, asset_id: uuid.UUID, *, for_update: bool = False) -> A | None:
        stmt = self._base().where(self.id_col == asset_id)
        if for_update:
            stmt = stmt.with_for_update()
        row = await self.s.scalar(stmt)
        return to_entity(row, self.entity_cls) if row else None

    async def update(self, asset: A) -> None:
        row = await self.s.scalar(self._base().where(self.id_col == asset.id))
        for f in dataclasses.fields(asset):
            setattr(row, RENAMES.get(f.name, f.name), getattr(asset, f.name))
        await self.s.flush()

    async def delete(self, asset_id: uuid.UUID) -> bool:
        res = await self.s.execute(delete(self.model).where(self.model.tenant_id == self.tenant_id,
                                                            self.id_col == asset_id))
        return res.rowcount > 0

    async def list(self, offset: int, limit: int, filters: dict[str, Any], q: str | None) -> tuple[list[A], int]:
        stmt = self._base()
        for key, value in filters.items():
            stmt = stmt.where(getattr(self.model, key) == value)
        if q:
            like = f"%{q}%"
            stmt = stmt.where(or_(*[getattr(self.model, c).ilike(like) for c in self.search_columns]))
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self.s.scalars(stmt.order_by(self.model.created_at.desc()).offset(offset).limit(limit))
        return [to_entity(r, self.entity_cls) for r in rows], int(total or 0)

    async def exists(self, **criteria: Any) -> bool:
        stmt = select(func.count()).select_from(self.model).where(self.model.tenant_id == self.tenant_id)
        for key, value in criteria.items():
            stmt = stmt.where(getattr(self.model, key) == value)
        return bool(await self.s.scalar(stmt))

    async def count_by(self, column: str) -> dict[str, int]:
        col = getattr(self.model, column)
        rows = await self.s.execute(select(col, func.count()).where(self.model.tenant_id == self.tenant_id)
                                    .group_by(col))
        return {k: int(v) for k, v in rows.all()}


class PostgresAssignmentRepository(AssignmentRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s = session
        self.tenant_id = tenant_id

    async def add(self, record: HardwareAssignment) -> None:
        self.s.add(to_model(record, HardwareAssignmentModel))
        await self.s.flush()

    async def history(self, hardware_id: uuid.UUID) -> list[HardwareAssignment]:
        rows = await self.s.scalars(
            select(HardwareAssignmentModel)
            .where(HardwareAssignmentModel.tenant_id == self.tenant_id,
                   HardwareAssignmentModel.hardware_id == hardware_id)
            .order_by(HardwareAssignmentModel.created_at.desc()))
        return [to_entity(r, HardwareAssignment) for r in rows]


class PostgresExpiryQuery(ExpiryQuery):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s = session
        self.tenant_id = tenant_id

    async def expiring_between(self, start: date, end: date) -> list[ExpiringItem]:
        out: list[ExpiringItem] = []
        L, D, H = LicenseSubscriptionModel, DomainCertificateModel, HardwareAssetModel
        for row in await self.s.scalars(select(L).where(L.tenant_id == self.tenant_id,
                                                        L.expiry_date.between(start, end))):
            out.append(ExpiringItem("licenses_subscriptions", row.item_id, row.product_name, row.expiry_date,
                                    (row.expiry_date - start).days, row.item_type))
        for row in await self.s.scalars(select(D).where(D.tenant_id == self.tenant_id,
                                                        D.expiry_date.between(start, end))):
            title = row.domain_name + (" (SSL/TLS)" if row.record_type == "ssl_tls" else " (Domain)")
            out.append(ExpiringItem(DomainCertificate.MODULE, row.record_id, title, row.expiry_date,
                                    (row.expiry_date - start).days, row.record_type))
        for row in await self.s.scalars(select(H).where(H.tenant_id == self.tenant_id,
                                                        H.warranty_expiry.between(start, end),
                                                        H.status.notin_(["retired", "disposed"]))):
            out.append(ExpiringItem("hardware_assets", row.hardware_id, f"{row.asset_tag} warranty",
                                    row.warranty_expiry, (row.warranty_expiry - start).days, "warranty"))
        return out
