"""SuperAdmin: onboard a tenant with default roles and its first administrator."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from common_errors import BadRequestError, ConflictError
from tenant_auth import full_access_matrix, read_only_matrix

from ...domain.entities.role import READ_ONLY_ROLE, TENANT_ADMIN_ROLE, Role
from ...domain.entities.tenant import Tenant
from ...domain.entities.user import User
from ...domain.repositories.interfaces import IdentityUnitOfWork
from ...domain.value_objects.auth_provider import AuthProvider
from ...domain.value_objects.password_policy import password_policy_violations
from ...domain.value_objects.permission_matrix import PermissionMatrix
from ..services.password_hasher import PasswordHasher
from ..services.ports import IdentityEventPublisher


@dataclass
class OnboardTenantCommand:
    name: str
    subdomain: str
    admin_full_name: str
    admin_email: str
    admin_password: str


@dataclass
class OnboardTenantResult:
    tenant_id: uuid.UUID
    name: str
    subdomain: str
    status: str
    admin_user_id: uuid.UUID
    created_at: datetime


class OnboardTenant:
    def __init__(self, uow_factory: Callable[[uuid.UUID], IdentityUnitOfWork], hasher: PasswordHasher,
                 publisher: IdentityEventPublisher):
        self.uow_factory = uow_factory
        self.hasher = hasher
        self.publisher = publisher

    async def execute(self, cmd: OnboardTenantCommand) -> OnboardTenantResult:
        problems = password_policy_violations(cmd.admin_password)
        if problems:
            raise BadRequestError("admin_password must contain " + ", ".join(problems))
        try:
            tenant = Tenant(name=cmd.name.strip(), subdomain=cmd.subdomain)
        except ValueError as exc:
            raise BadRequestError(str(exc)) from exc

        admin_role = Role(tenant.tenant_id, TENANT_ADMIN_ROLE,
                          PermissionMatrix.from_mapping(full_access_matrix()), is_system=True)
        read_role = Role(tenant.tenant_id, READ_ONLY_ROLE,
                         PermissionMatrix.from_mapping(read_only_matrix()), is_system=True)
        admin = User(
            tenant_id=tenant.tenant_id,
            email=cmd.admin_email,
            full_name=cmd.admin_full_name,
            auth_provider=AuthProvider.LOCAL,
            password_hash=await self.hasher.hash(cmd.admin_password),
            role_id=admin_role.role_id,
        )
        async with self.uow_factory(tenant.tenant_id) as uow:
            if await uow.tenants.subdomain_exists(tenant.subdomain):
                raise ConflictError(f"Subdomain '{tenant.subdomain}' is already registered")
            await uow.tenants.add(tenant)
            await uow.roles.add(admin_role)
            await uow.roles.add(read_role)
            await uow.users.add(admin)
        await self.publisher.tenant_onboarded(tenant.tenant_id, admin.user_id)
        return OnboardTenantResult(tenant.tenant_id, tenant.name, tenant.subdomain, tenant.status,
                                   admin.user_id, tenant.created_at)
