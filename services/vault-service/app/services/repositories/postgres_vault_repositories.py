from __future__ import annotations

import dataclasses
import uuid
from typing import Any

from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.credential import AuditEvent, Credential, CredentialShare
from app.services.repositories.interfaces import AuditLogRepository, CredentialRepository, ShareRepository
from app.models.db.vault_models import AuditLogModel, CredentialModel, ShareModel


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
        await self.s.execute(delete(ShareModel).where(ShareModel.tenant_id == self.t, ShareModel.vault_id == vault_id))
        await self.s.execute(delete(CredentialModel).where(CredentialModel.tenant_id == self.t,
                                                           CredentialModel.vault_id == vault_id))

    async def list(self, offset: int, limit: int, filters: dict[str, Any], visible_to: uuid.UUID | None = None,
                   search_usernames: bool = True) -> tuple[list[Credential], int]:
        stmt = self._base()
        if visible_to is not None:
            shared = exists().where(ShareModel.tenant_id == CredentialModel.tenant_id,
                                    ShareModel.vault_id == CredentialModel.vault_id, ShareModel.user_id == visible_to)
            stmt = stmt.where(or_(CredentialModel.credential_type == "global",
                                  CredentialModel.created_by == visible_to, shared))
        if q := filters.pop("q", None):
            like = f"%{q}%"
            # People who only ever see masked usernames must not be able to probe them by searching.
            columns = [CredentialModel.title, CredentialModel.target_url]
            if search_usernames:
                columns.append(CredentialModel.username)
            stmt = stmt.where(or_(*(c.ilike(like) for c in columns)))
        for key, value in filters.items():
            stmt = stmt.where(getattr(CredentialModel, key) == value)
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self.s.scalars(stmt.order_by(CredentialModel.title).offset(offset).limit(limit))
        return [_to_entity(r, Credential) for r in rows], int(total or 0)


class PostgresShareRepository(ShareRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    async def for_credentials(self, vault_ids: list[uuid.UUID]) -> list[CredentialShare]:
        if not vault_ids:
            return []
        rows = await self.s.scalars(select(ShareModel).where(ShareModel.tenant_id == self.t,
                                                             ShareModel.vault_id.in_(vault_ids))
                                    .order_by(ShareModel.created_at))
        return [_to_entity(r, CredentialShare) for r in rows]

    async def is_shared_with(self, vault_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        return bool(await self.s.scalar(select(func.count()).select_from(ShareModel).where(
            ShareModel.tenant_id == self.t, ShareModel.vault_id == vault_id, ShareModel.user_id == user_id)))

    async def add(self, share: CredentialShare) -> bool:
        if await self.is_shared_with(share.vault_id, share.user_id):
            return False
        self.s.add(_to_model(share, ShareModel))
        await self.s.flush()
        return True

    async def remove(self, vault_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        result = await self.s.execute(delete(ShareModel).where(
            ShareModel.tenant_id == self.t, ShareModel.vault_id == vault_id, ShareModel.user_id == user_id))
        return bool(result.rowcount)

    async def remove_all(self, vault_id: uuid.UUID) -> list[uuid.UUID]:
        users = list(await self.s.scalars(select(ShareModel.user_id).where(
            ShareModel.tenant_id == self.t, ShareModel.vault_id == vault_id)))
        await self.s.execute(delete(ShareModel).where(ShareModel.tenant_id == self.t, ShareModel.vault_id == vault_id))
        return users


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
