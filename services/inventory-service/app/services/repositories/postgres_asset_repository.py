"""Generic SQLAlchemy repository mapping dataclass entities <-> ORM rows by field name."""

from __future__ import annotations

import dataclasses
import uuid
from datetime import date, datetime
from typing import Any, Generic, TypeVar

from sqlalchemy import Date, cast, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.assets import (
    Asset,
    DomainCertificate,
    ExpiringItem,
    HardwareAssignment,
)
from app.services.repositories.interfaces import (
    AnalyticsQuery,
    AssetRepository,
    AssignmentRepository,
    ExpiryQuery,
    VmOsOptionRepository,
)
from app.models.db.inventory_models import (
    DomainCertificateModel,
    HardwareAssetModel,
    HardwareAssignmentModel,
    LicenseSubscriptionModel,
    VirtualMachineModel,
    VmOsOptionModel,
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


class PostgresAnalyticsQuery(AnalyticsQuery):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s = session
        self.tenant_id = tenant_id

    async def vm_capacity(self) -> dict[str, int]:
        V = VirtualMachineModel
        row = (await self.s.execute(
            select(func.coalesce(func.sum(V.vcpu), 0), func.coalesce(func.sum(V.ram_gb), 0),
                   func.coalesce(func.sum(V.storage_gb), 0))
            .where(V.tenant_id == self.tenant_id, V.status != "decommissioned"))).one()
        return {"vcpu": int(row[0]), "ram_gb": int(row[1]), "storage_gb": int(row[2])}

    async def license_seats(self, limit: int) -> list[dict[str, Any]]:
        L = LicenseSubscriptionModel
        rows = await self.s.execute(
            select(L.item_id, L.product_name, L.vendor, L.item_type, L.total_seats, L.used_seats, L.expiry_date)
            .where(L.tenant_id == self.tenant_id, L.total_seats > 0)
            .order_by(L.total_seats.desc(), L.product_name).limit(limit))
        return [dict(r._mapping) for r in rows]

    async def seat_totals(self) -> dict[str, int]:
        L = LicenseSubscriptionModel
        row = (await self.s.execute(
            select(func.coalesce(func.sum(L.total_seats), 0), func.coalesce(func.sum(L.used_seats), 0))
            .where(L.tenant_id == self.tenant_id))).one()
        return {"total": int(row[0]), "used": int(row[1])}

    async def assignment_activity(self, since: datetime) -> list[tuple[date, str, int]]:
        A = HardwareAssignmentModel
        day = cast(A.created_at, Date)
        rows = await self.s.execute(
            select(day, A.action, func.count())
            .where(A.tenant_id == self.tenant_id, A.created_at >= since)
            .group_by(day, A.action).order_by(day))
        return [(d, action, int(n)) for d, action, n in rows.all()]


class PostgresVmOsOptionRepository(VmOsOptionRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s = session
        self.tenant_id = tenant_id

    async def list(self) -> list[str]:
        O = VmOsOptionModel
        rows = await self.s.scalars(select(O.name).where(O.tenant_id == self.tenant_id)
                                    .order_by(O.sort_order, O.name))
        return list(rows)

    async def replace(self, names: list[str]) -> None:
        await self.s.execute(delete(VmOsOptionModel).where(VmOsOptionModel.tenant_id == self.tenant_id))
        self.s.add_all([VmOsOptionModel(tenant_id=self.tenant_id, option_id=uuid.uuid4(), name=n, sort_order=i)
                        for i, n in enumerate(names)])
        await self.s.flush()
