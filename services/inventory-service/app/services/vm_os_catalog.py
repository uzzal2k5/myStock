"""Per-tenant list of operating systems offered when recording a VM's OS."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Callable

from common_errors import BadRequestError

from app.models.vm_os_catalog import DEFAULT_VM_OS_OPTIONS, normalise_os_options
from app.services.repositories.interfaces import InventoryUnitOfWork


@dataclass(frozen=True)
class OsOptions:
    items: list[str]
    is_default: bool


class VmOsCatalog:
    def __init__(self, uow_factory: Callable[[uuid.UUID], InventoryUnitOfWork],
                 defaults: tuple[str, ...] = DEFAULT_VM_OS_OPTIONS):
        self.uow_factory = uow_factory
        self.defaults = defaults

    async def get(self, tenant_id: uuid.UUID) -> OsOptions:
        async with self.uow_factory(tenant_id) as uow:
            names = await uow.os_options.list()
        if not names:
            return OsOptions(items=list(self.defaults), is_default=True)
        return OsOptions(items=names, is_default=False)

    async def replace(self, tenant_id: uuid.UUID, names: list[str]) -> OsOptions:
        """Save the tenant's list. An empty list goes back to the built-in defaults."""
        try:
            clean = normalise_os_options(names)
        except ValueError as exc:
            raise BadRequestError(str(exc)) from exc
        async with self.uow_factory(tenant_id) as uow:
            await uow.os_options.replace(clean)
        return await self.get(tenant_id)
