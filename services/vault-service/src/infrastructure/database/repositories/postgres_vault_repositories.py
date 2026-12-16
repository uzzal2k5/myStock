from __future__ import annotations

import dataclasses
import uuid
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ....domain.entities.credential import AuditEvent, Credential
from ....domain.repositories.interfaces import AuditLogRepository, CredentialRepository
from ..models.vault_models import AuditLogModel, CredentialModel


def _to_model(entity: Any, cls: type) -> Any:
    return cls(**{f.name: getattr(entity, f.name) for f in dataclasses.fields(entity)})


def _to_entity(row: Any, cls: type) -> Any:
    return cls(**{f.name: getattr(row, f.name) for f in dataclasses.fields(cls)})


class PostgresCredentialRepository(CredentialRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    def _base(self):
        return select(CredentialModel).where(CredentialModel.tenant_id == self.t)

    async def add(self, credential: Credential) -> None:
        self.s.add(_to_model(credential, CredentialModel))
        await self.s.flush()

    async def get(self, vault_id: uuid.UUID, *, for_update: bool = False) -> Credential | None:
        stmt = self._base().where(CredentialModel.vault_id == vault_id)
        row = await self.s.scalar(stmt.with_for_update() if for_update else stmt)
        return _to_entity(row, Credential) if row else None

    async def update(self, credential: Credential) -> None:
        row = await self.s.scalar(self._base().where(CredentialModel.vault_id == credential.vault_id))
        for f in dataclasses.fields(credential):
            setattr(row, f.name, getattr(credential, f.name))
        await self.s.flush()

    async def delete(self, vault_id: uuid.UUID) -> None:
        await self.s.execute(delete(CredentialModel).where(CredentialModel.tenant_id == self.t,
                                                           CredentialModel.vault_id == vault_id))

    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[Credential], int]:
        stmt = self._base()
        if q := filters.pop("q", None):
            like = f"%{q}%"
            stmt = stmt.where(or_(CredentialModel.title.ilike(like), CredentialModel.target_url.ilike(like),
                                  CredentialModel.username.ilike(like)))
        for key, value in filters.items():
            stmt = stmt.where(getattr(CredentialModel, key) == value)
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self.s.scalars(stmt.order_by(CredentialModel.title).offset(offset).limit(limit))
        return [_to_entity(r, Credential) for r in rows], int(total or 0)


class PostgresAuditLogRepository(AuditLogRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    async def append(self, event: AuditEvent) -> None:
        self.s.add(_to_model(event, AuditLogModel))
        await self.s.flush()

    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[AuditEvent], int]:
        stmt = select(AuditLogModel).where(AuditLogModel.tenant_id == self.t)
        if since := filters.pop("since", None):
            stmt = stmt.where(AuditLogModel.created_at >= since)
        if until := filters.pop("until", None):
            stmt = stmt.where(AuditLogModel.created_at <= until)
        for key, value in filters.items():
            stmt = stmt.where(getattr(AuditLogModel, key) == value)
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self.s.scalars(stmt.order_by(AuditLogModel.created_at.desc()).offset(offset).limit(limit))
        return [_to_entity(r, AuditEvent) for r in rows], int(total or 0)
