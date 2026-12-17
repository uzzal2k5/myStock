"""Repository ports (implemented in infrastructure/database/repositories)."""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from typing import Any

from app.models.audit_entry import AdminAuditEntry
from app.models.role import Role
from app.models.tenant import Tenant
from app.models.user import User


class TenantRepository(ABC):
    @abstractmethod
    async def add(self, tenant: Tenant) -> None: ...

    @abstractmethod
    async def get(self, tenant_id: uuid.UUID) -> Tenant | None: ...

    @abstractmethod
    async def get_by_slug(self, slug: str) -> Tenant | None: ...

    @abstractmethod
    async def slug_exists(self, slug: str) -> bool: ...

    @abstractmethod
    async def rename(self, tenant_id: uuid.UUID, name: str) -> None: ...

    @abstractmethod
    async def list_by_status(self, status: str) -> list[Tenant]: ...

    @abstractmethod
    async def get_by_domain(self, domain: str) -> Tenant | None: ...

    @abstractmethod
    async def save_domain(self, tenant: Tenant) -> None:
        """Persist custom_domain, domain_status, domain_token and the domain timestamps."""


class RoleRepository(ABC):
    @abstractmethod
    async def add(self, role: Role) -> None: ...

    @abstractmethod
    async def get(self, role_id: uuid.UUID) -> Role | None: ...

    @abstractmethod
    async def get_by_name(self, name: str) -> Role | None: ...

    @abstractmethod
    async def update(self, role: Role) -> None: ...

    @abstractmethod
    async def list(self, offset: int, limit: int) -> tuple[list[Role], int]: ...


class UserRepository(ABC):
    @abstractmethod
    async def add(self, user: User) -> None: ...

    @abstractmethod
    async def get(self, user_id: uuid.UUID) -> User | None: ...

    @abstractmethod
    async def get_by_email(self, email: str) -> User | None: ...

    @abstractmethod
    async def update(self, user: User) -> None: ...

    @abstractmethod
    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[User], int]: ...

    @abstractmethod
    async def ids_with_role(self, role_id: uuid.UUID) -> list[uuid.UUID]: ...

    @abstractmethod
    async def count_active_admins(self) -> int: ...

    @abstractmethod
    async def count_active_local_admins(self) -> int: ...


class AdminAuditRepository(ABC):
    @abstractmethod
    async def append(self, entry: AdminAuditEntry) -> None: ...

    @abstractmethod
    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[AdminAuditEntry], int]: ...


class IdentityUnitOfWork(ABC):
    """Transaction bound to a single tenant (RLS ``app.current_tenant``)."""

    tenants: TenantRepository
    roles: RoleRepository
    users: UserRepository
    audit: AdminAuditRepository

    async def __aenter__(self) -> "IdentityUnitOfWork":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None
