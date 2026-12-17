"""Tenant profile (name + human-readable Tenant ID) and the admin audit log query."""

from __future__ import annotations

import uuid
from typing import Any, Callable

from common_errors import BadRequestError, NotFoundError

from app.models.audit_entry import Actor, AdminAuditEntry
from app.models.tenant import Tenant
from app.services.repositories.interfaces import IdentityUnitOfWork


class TenantAdministration:
    def __init__(self, uow_factory: Callable[[uuid.UUID], IdentityUnitOfWork]):
        self.uow_factory = uow_factory

    async def profile(self, tenant_id: uuid.UUID) -> Tenant:
        async with self.uow_factory(tenant_id) as uow:
            tenant = await uow.tenants.get(tenant_id)
        if tenant is None:
            raise NotFoundError("Tenant not found")
        return tenant

    async def find(self, ref: str) -> Tenant | None:
        from app.services.tenant_lookup import resolve_tenant

        tenant = await resolve_tenant(self.uow_factory, ref)
        return tenant if tenant and tenant.is_active else None

    async def rename(self, tenant_id: uuid.UUID, name: str, actor: Actor) -> Tenant:
        """Change the display name. The Tenant ID (slug) is what people sign in with, so it never changes."""
        name = name.strip()
        if len(name) < 2:
            raise BadRequestError("name must be at least 2 characters")
        async with self.uow_factory(tenant_id) as uow:
            tenant = await uow.tenants.get(tenant_id)
            if tenant is None:
                raise NotFoundError("Tenant not found")
            if name != tenant.name:
                await uow.tenants.rename(tenant_id, name)
                await uow.audit.append(AdminAuditEntry(
                    tenant_id=tenant_id, action="tenant.renamed", target_type="tenant", target_id=tenant.slug,
                    actor_id=actor.user_id, actor_email=actor.email,
                    details={"changes": {"name": {"from": tenant.name, "to": name}}}))
                tenant.name = name
        return tenant

    async def audit_log(self, tenant_id: uuid.UUID, offset: int, limit: int,
                        filters: dict[str, Any]) -> tuple[list[AdminAuditEntry], int]:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.audit.list(offset, limit, filters)
