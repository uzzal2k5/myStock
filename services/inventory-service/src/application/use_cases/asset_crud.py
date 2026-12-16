"""Generic tenant-scoped CRUD use case shared by VMs, hardware, licenses and domains/certs."""

from __future__ import annotations

import uuid
from typing import Any, Callable, Generic, TypeVar

from common_errors import BadRequestError, ConflictError, NotFoundError

from ...domain.entities.assets import Asset, DomainRuleViolation
from ...domain.repositories.interfaces import AssetRepository, InventoryUnitOfWork
from ..services.asset_side_effects import AssetSideEffects

A = TypeVar("A", bound=Asset)


class AssetCrud(Generic[A]):
    #: per-module uniqueness constraints checked before insert, e.g. ("asset_tag",)
    unique_fields: tuple[str, ...] = ()

    def __init__(self, uow_factory: Callable[[uuid.UUID], InventoryUnitOfWork], repo_name: str,
                 entity_cls: type[A], effects: AssetSideEffects, unique_fields: tuple[str, ...] = ()):
        self.uow_factory = uow_factory
        self.repo_name = repo_name
        self.entity_cls = entity_cls
        self.effects = effects
        self.unique_fields = unique_fields

    def _repo(self, uow: InventoryUnitOfWork) -> AssetRepository:
        return getattr(uow, self.repo_name)

    async def list(self, tenant_id: uuid.UUID, offset: int, limit: int, filters: dict[str, Any],
                   q: str | None) -> tuple[list[A], int]:
        async with self.uow_factory(tenant_id) as uow:
            return await self._repo(uow).list(offset, limit, {k: v for k, v in filters.items() if v is not None}, q)

    async def get(self, tenant_id: uuid.UUID, asset_id: uuid.UUID) -> A:
        async with self.uow_factory(tenant_id) as uow:
            asset = await self._repo(uow).get(asset_id)
        if asset is None:
            raise NotFoundError(f"{self.entity_cls.__name__} not found")
        return asset

    async def create(self, tenant_id: uuid.UUID, data: dict[str, Any]) -> A:
        try:
            asset = self.entity_cls(tenant_id=tenant_id, **data)
            asset.validate()
        except (DomainRuleViolation, ValueError) as exc:
            raise BadRequestError(str(exc)) from exc
        async with self.uow_factory(tenant_id) as uow:
            repo = self._repo(uow)
            for f in self.unique_fields:
                if getattr(asset, f, None) and await repo.exists(**{f: getattr(asset, f)}):
                    raise ConflictError(f"{f} '{getattr(asset, f)}' already exists")
            await repo.add(asset)
        await self.effects.created([asset])
        return asset

    async def update(self, tenant_id: uuid.UUID, asset_id: uuid.UUID, changes: dict[str, Any]) -> A:
        async with self.uow_factory(tenant_id) as uow:
            repo = self._repo(uow)
            asset = await repo.get(asset_id, for_update=True)
            if asset is None:
                raise NotFoundError(f"{self.entity_cls.__name__} not found")
            previous_metric = asset.counter_metric()
            for f in self.unique_fields:
                if f in changes and changes[f] != getattr(asset, f) and await repo.exists(**{f: changes[f]}):
                    raise ConflictError(f"{f} '{changes[f]}' already exists")
            try:
                asset.apply(changes)
            except (DomainRuleViolation, ValueError) as exc:
                raise BadRequestError(str(exc)) from exc
            await repo.update(asset)
        await self.effects.updated(previous_metric, asset)
        return asset

    async def delete(self, tenant_id: uuid.UUID, asset_id: uuid.UUID) -> None:
        async with self.uow_factory(tenant_id) as uow:
            repo = self._repo(uow)
            asset = await repo.get(asset_id, for_update=True)
            if asset is None:
                raise NotFoundError(f"{self.entity_cls.__name__} not found")
            await repo.delete(asset_id)
        await self.effects.deleted(asset)
