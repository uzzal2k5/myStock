"""Resolve the Tenant ID people type (human-readable slug, or the internal UUID) to a tenant."""

from __future__ import annotations

import uuid
from typing import Callable

from app.models.tenant import Tenant
from app.services.repositories.interfaces import IdentityUnitOfWork


async def resolve_tenant(uow_factory: Callable[[uuid.UUID | None], IdentityUnitOfWork],
                         ref: str | uuid.UUID) -> Tenant | None:
    if isinstance(ref, uuid.UUID):
        tenant_uuid: uuid.UUID | None = ref
    else:
        try:
            tenant_uuid = uuid.UUID(str(ref).strip())
        except ValueError:
            tenant_uuid = None
    async with uow_factory(None) as uow:
        if tenant_uuid is not None:
            return await uow.tenants.get(tenant_uuid)
        return await uow.tenants.get_by_slug(str(ref))
