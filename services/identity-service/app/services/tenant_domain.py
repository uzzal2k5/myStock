"""Personalise Tenant Domain: a Tenant Administrator gives the portal its own domain.

Flow: save (pending, a TXT token is issued) -> publish the TXT record -> verify -> verified.
Every change needs the domain typed a second time (confirm) and lands in the admin audit log.
Only a verified domain is used to recognise the tenant at sign-in.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Callable

from common_errors import BadRequestError, ConflictError, NotFoundError

from app.models.audit_entry import Actor, AdminAuditEntry
from app.models.tenant import Tenant
from app.models.tenant_domain import (
    DomainStatus,
    challenge_name,
    challenge_value,
    new_token,
    normalize_domain,
)
from app.services.ports import DomainTxtResolver
from app.services.repositories.interfaces import IdentityUnitOfWork


def _domain(raw: str) -> str:
    try:
        return normalize_domain(raw)
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc


class TenantDomainAdministration:
    def __init__(self, uow_factory: Callable[[uuid.UUID | None], IdentityUnitOfWork], resolver: DomainTxtResolver):
        self.uow_factory = uow_factory
        self.resolver = resolver

    async def _load(self, uow: IdentityUnitOfWork, tenant_id: uuid.UUID) -> Tenant:
        tenant = await uow.tenants.get(tenant_id)
        if tenant is None:
            raise NotFoundError("Tenant not found")
        return tenant

    async def get(self, tenant_id: uuid.UUID) -> Tenant:
        async with self.uow_factory(tenant_id) as uow:
            return await self._load(uow, tenant_id)

    async def set_domain(self, tenant_id: uuid.UUID, raw: str, confirm: str, actor: Actor) -> Tenant:
        domain = _domain(raw)
        if (confirm or "").strip().lower().rstrip(".") not in {domain, raw.strip().lower().rstrip(".")}:
            raise BadRequestError("Type the domain a second time to confirm the change")
        async with self.uow_factory(tenant_id) as uow:
            tenant = await self._load(uow, tenant_id)
            if tenant.custom_domain == domain:
                return tenant  # unchanged: keep its token and verification
            owner = await uow.tenants.get_by_domain(domain)
            if owner is not None and owner.tenant_id != tenant_id:
                raise ConflictError("This domain is already used by another organisation")
            previous = tenant.custom_domain
            now = datetime.now(timezone.utc)
            tenant.custom_domain, tenant.domain_status, tenant.domain_token = domain, DomainStatus.PENDING.value, new_token()
            tenant.domain_updated_at, tenant.domain_verified_at = now, None
            await uow.tenants.save_domain(tenant)
            await uow.audit.append(AdminAuditEntry(
                tenant_id=tenant_id, action="tenant.domain_set", target_type="tenant", target_id=tenant.slug,
                actor_id=actor.user_id, actor_email=actor.email,
                details={"changes": {"custom_domain": {"from": previous, "to": domain}}, "status": "pending"}))
        return tenant

    async def verify(self, tenant_id: uuid.UUID, actor: Actor) -> tuple[Tenant, bool]:
        """Look the TXT record up; True when it matches (the domain becomes verified)."""
        tenant = await self.get(tenant_id)
        if not tenant.custom_domain or not tenant.domain_token:
            raise BadRequestError("Save a domain before verifying it")
        if tenant.domain_status == DomainStatus.VERIFIED.value:
            return tenant, True
        expected = challenge_value(tenant.domain_token)
        found = await self.resolver.txt_records(challenge_name(tenant.custom_domain))
        ok = any(value.strip() == expected for value in found)
        async with self.uow_factory(tenant_id) as uow:
            current = await self._load(uow, tenant_id)
            if current.custom_domain != tenant.custom_domain:
                raise ConflictError("The domain changed while it was being verified; try again")
            if ok:
                current.domain_status, current.domain_verified_at = DomainStatus.VERIFIED.value, datetime.now(timezone.utc)
                await uow.tenants.save_domain(current)
            await uow.audit.append(AdminAuditEntry(
                tenant_id=tenant_id, action="tenant.domain_verified" if ok else "tenant.domain_verify_failed",
                target_type="tenant", target_id=current.slug, actor_id=actor.user_id, actor_email=actor.email,
                details={"custom_domain": current.custom_domain, "txt_records_found": len(found)}))
        return current, ok

    async def remove(self, tenant_id: uuid.UUID, confirm: str, actor: Actor) -> Tenant:
        async with self.uow_factory(tenant_id) as uow:
            tenant = await self._load(uow, tenant_id)
            if not tenant.custom_domain:
                return tenant
            if (confirm or "").strip().lower().rstrip(".") != tenant.custom_domain:
                raise BadRequestError("Type the current domain to confirm removing it")
            previous = tenant.custom_domain
            tenant.custom_domain, tenant.domain_status, tenant.domain_token = None, DomainStatus.NONE.value, None
            tenant.domain_updated_at, tenant.domain_verified_at = datetime.now(timezone.utc), None
            await uow.tenants.save_domain(tenant)
            await uow.audit.append(AdminAuditEntry(
                tenant_id=tenant_id, action="tenant.domain_removed", target_type="tenant", target_id=tenant.slug,
                actor_id=actor.user_id, actor_email=actor.email,
                details={"changes": {"custom_domain": {"from": previous, "to": None}}}))
        return tenant

    async def tenant_for_host(self, host: str) -> Tenant | None:
        """The active tenant whose VERIFIED domain is `host` (sign-in page pre-fills its Tenant ID)."""
        try:
            domain = normalize_domain(host)
        except ValueError:
            return None
        async with self.uow_factory(None) as uow:
            tenant = await uow.tenants.get_by_domain(domain)
        if tenant and tenant.is_active and tenant.domain_status == DomainStatus.VERIFIED.value:
            return tenant
        return None
