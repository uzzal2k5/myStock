"""Laptop/device assignment with handover history, and PO-driven bulk provisioning."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Callable

from common_errors import BadRequestError, ConflictError, NotFoundError

from ...domain.entities.assets import DomainRuleViolation, HardwareAsset, HardwareAssignment
from ...domain.repositories.interfaces import InventoryUnitOfWork
from ..services.asset_side_effects import AssetSideEffects


class HardwareLifecycle:
    def __init__(self, uow_factory: Callable[[uuid.UUID], InventoryUnitOfWork], effects: AssetSideEffects):
        self.uow_factory = uow_factory
        self.effects = effects

    async def assign(self, tenant_id: uuid.UUID, hardware_id: uuid.UUID, user_id: uuid.UUID | None,
                     actor_id: uuid.UUID, notes: str | None) -> HardwareAsset:
        async with self.uow_factory(tenant_id) as uow:
            asset = await uow.hardware.get(hardware_id, for_update=True)
            if asset is None:
                raise NotFoundError("HardwareAsset not found")
            if user_id is not None and asset.assigned_user_id == user_id:
                raise ConflictError("Asset is already assigned to this user")
            try:
                action = asset.assign_to(user_id)
            except DomainRuleViolation as exc:
                raise BadRequestError(str(exc)) from exc
            await uow.hardware.update(asset)
            await uow.assignments.add(HardwareAssignment(
                tenant_id=tenant_id, hardware_id=hardware_id, user_id=user_id, action=action,
                performed_by=actor_id, notes=notes))
        await self.effects.updated(asset.counter_metric(), asset)
        return asset

    async def history(self, tenant_id: uuid.UUID, hardware_id: uuid.UUID) -> list[HardwareAssignment]:
        async with self.uow_factory(tenant_id) as uow:
            if await uow.hardware.get(hardware_id) is None:
                raise NotFoundError("HardwareAsset not found")
            return await uow.assignments.history(hardware_id)

    async def provision_from_po(self, tenant_id: uuid.UUID, po_id: uuid.UUID,
                                items: list[dict[str, Any]]) -> list[HardwareAsset]:
        """Idempotent per asset_tag: re-running a conversion never duplicates assets."""
        created: list[HardwareAsset] = []
        async with self.uow_factory(tenant_id) as uow:
            for item in items:
                if await uow.hardware.exists(asset_tag=item["asset_tag"]):
                    continue
                asset = HardwareAsset(tenant_id=tenant_id, po_id=po_id, purchase_date=item.get("purchase_date")
                                      or date.today(), **{k: v for k, v in item.items() if k != "purchase_date"})
                try:
                    asset.validate()
                except (DomainRuleViolation, ValueError) as exc:
                    raise BadRequestError(str(exc)) from exc
                await uow.hardware.add(asset)
                created.append(asset)
        await self.effects.created(created)
        return created
