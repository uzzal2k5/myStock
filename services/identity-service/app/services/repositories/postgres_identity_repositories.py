"""Concrete PostgreSQL repositories. All queries are parameterised (SQLAlchemy Core/ORM)."""

from __future__ import annotations

import uuid
from typing import Any

from platform_logger import request_context
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_entry import AdminAuditEntry
from app.models.role import Role
from app.models.tenant import Tenant
from app.models.user import User
from app.services.repositories.interfaces import (
    AdminAuditRepository,
    RoleRepository,
    TenantRepository,
    UserRepository,
)
from app.models.permission_matrix import PermissionMatrix
from app.models.db.identity_models import AdminAuditModel, RoleModel, TenantModel, UserModel


def _tenant(m: TenantModel) -> Tenant:
    return Tenant(name=m.name, slug=m.slug, tenant_id=m.tenant_id, status=m.status,
                  created_at=m.created_at, custom_domain=m.custom_domain, domain_status=m.domain_status or "none",
                  domain_token=m.domain_token, domain_updated_at=m.domain_updated_at,
                  domain_verified_at=m.domain_verified_at)


def _role(m: RoleModel) -> Role:
    return Role(tenant_id=m.tenant_id, name=m.name, permissions=PermissionMatrix.from_mapping(m.permissions),
                role_id=m.role_id, is_system=m.is_system)


def _user(m: UserModel) -> User:
    return User(tenant_id=m.tenant_id, email=m.email, auth_provider=m.auth_provider, full_name=m.full_name,
                password_hash=m.password_hash, role_id=m.role_id, is_active=m.is_active, user_id=m.user_id,
                tenant_role=m.tenant_role, created_at=m.created_at)


class PostgresTenantRepository(TenantRepository):
    def __init__(self, session: AsyncSession):
        self.s = session

    async def add(self, tenant: Tenant) -> None:
        self.s.add(TenantModel(tenant_id=tenant.tenant_id, name=tenant.name, slug=tenant.slug,
                               status=tenant.status, created_at=tenant.created_at))
        await self.s.flush()

    async def get(self, tenant_id: uuid.UUID) -> Tenant | None:
        m = await self.s.get(TenantModel, tenant_id)
        return _tenant(m) if m else None

    async def get_by_slug(self, slug: str) -> Tenant | None:
        m = await self.s.scalar(select(TenantModel).where(TenantModel.slug == slug.strip().lower()))
        return _tenant(m) if m else None

    async def slug_exists(self, slug: str) -> bool:
        return bool(await self.s.scalar(select(func.count()).where(TenantModel.slug == slug)))

    async def rename(self, tenant_id: uuid.UUID, name: str) -> None:
        m = await self.s.get(TenantModel, tenant_id)
        m.name = name
        await self.s.flush()

    async def list_by_status(self, status: str) -> list[Tenant]:
        rows = await self.s.scalars(select(TenantModel).where(TenantModel.status == status))
        return [_tenant(m) for m in rows]

    async def get_by_domain(self, domain: str) -> Tenant | None:
        m = await self.s.scalar(select(TenantModel).where(TenantModel.custom_domain == domain))
        return _tenant(m) if m else None

    async def save_domain(self, tenant: Tenant) -> None:
        m = await self.s.get(TenantModel, tenant.tenant_id)
        m.custom_domain, m.domain_status, m.domain_token = tenant.custom_domain, tenant.domain_status, tenant.domain_token
        m.domain_updated_at, m.domain_verified_at = tenant.domain_updated_at, tenant.domain_verified_at
        await self.s.flush()


class PostgresRoleRepository(RoleRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s = session
        self.tenant_id = tenant_id

    async def add(self, role: Role) -> None:
        self.s.add(RoleModel(tenant_id=role.tenant_id, role_id=role.role_id, name=role.name,
                             permissions=role.permissions.as_dict(), is_system=role.is_system))
        await self.s.flush()

    async def get(self, role_id: uuid.UUID) -> Role | None:
        m = await self.s.get(RoleModel, (self.tenant_id, role_id))
        return _role(m) if m else None

    async def get_by_name(self, name: str) -> Role | None:
        m = await self.s.scalar(select(RoleModel).where(RoleModel.tenant_id == self.tenant_id,
                                                         RoleModel.name == name))
        return _role(m) if m else None

    async def update(self, role: Role) -> None:
        m = await self.s.get(RoleModel, (self.tenant_id, role.role_id))
        m.name, m.permissions = role.name, role.permissions.as_dict()
        await self.s.flush()

    async def list(self, offset: int, limit: int) -> tuple[list[Role], int]:
        base = select(RoleModel).where(RoleModel.tenant_id == self.tenant_id)
        total = await self.s.scalar(select(func.count()).select_from(base.subquery()))
        rows = await self.s.scalars(base.order_by(RoleModel.name).offset(offset).limit(limit))
        return [_role(m) for m in rows], int(total or 0)


class PostgresUserRepository(UserRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s = session
        self.tenant_id = tenant_id

    async def add(self, user: User) -> None:
        self.s.add(UserModel(tenant_id=user.tenant_id, user_id=user.user_id, email=user.email,
                             full_name=user.full_name, auth_provider=user.auth_provider.value,
                             password_hash=user.password_hash, role_id=user.role_id, is_active=user.is_active,
                             tenant_role=user.tenant_role.value, created_at=user.created_at))
        await self.s.flush()

    async def get(self, user_id: uuid.UUID) -> User | None:
        m = await self.s.get(UserModel, (self.tenant_id, user_id))
        return _user(m) if m else None

    async def get_by_email(self, email: str) -> User | None:
        m = await self.s.scalar(select(UserModel).where(UserModel.tenant_id == self.tenant_id,
                                                         UserModel.email == email.lower()))
        return _user(m) if m else None

    async def update(self, user: User) -> None:
        m = await self.s.get(UserModel, (self.tenant_id, user.user_id))
        m.full_name, m.is_active, m.role_id, m.password_hash, m.tenant_role, m.auth_provider = (
            user.full_name, user.is_active, user.role_id, user.password_hash, user.tenant_role.value,
            user.auth_provider.value)
        await self.s.flush()

    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[User], int]:
        stmt = select(UserModel).where(UserModel.tenant_id == self.tenant_id)
        if filters.get("q"):
            like = f"%{filters['q'].lower()}%"
            stmt = stmt.where(or_(UserModel.email.ilike(like), UserModel.full_name.ilike(like)))
        if filters.get("is_active") is not None:
            stmt = stmt.where(UserModel.is_active == filters["is_active"])
        if filters.get("auth_provider"):
            stmt = stmt.where(UserModel.auth_provider == filters["auth_provider"])
        if filters.get("tenant_role"):
            stmt = stmt.where(UserModel.tenant_role == filters["tenant_role"])
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self.s.scalars(stmt.order_by(UserModel.email).offset(offset).limit(limit))
        return [_user(m) for m in rows], int(total or 0)

    async def ids_with_role(self, role_id: uuid.UUID) -> list[uuid.UUID]:
        rows = await self.s.scalars(select(UserModel.user_id).where(UserModel.tenant_id == self.tenant_id,
                                                                     UserModel.role_id == role_id))
        return list(rows)

    async def count_active_local_admins(self) -> int:
        return int(await self.s.scalar(select(func.count()).where(
            UserModel.tenant_id == self.tenant_id, UserModel.tenant_role == "tenant_admin",
            UserModel.auth_provider == "local", UserModel.is_active.is_(True))) or 0)

    async def count_active_admins(self) -> int:
        return int(await self.s.scalar(select(func.count()).where(
            UserModel.tenant_id == self.tenant_id, UserModel.tenant_role == "tenant_admin",
            UserModel.is_active.is_(True))) or 0)


class PostgresAdminAuditRepository(AdminAuditRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s = session
        self.tenant_id = tenant_id

    async def append(self, entry: AdminAuditEntry) -> None:
        source = request_context()
        self.s.add(AdminAuditModel(tenant_id=entry.tenant_id, audit_id=entry.audit_id, actor_id=entry.actor_id,
                                   actor_email=entry.actor_email, action=entry.action,
                                   target_type=entry.target_type, target_id=entry.target_id,
                                   details=entry.details, created_at=entry.created_at,
                                   source_ip=entry.source_ip or source["source_ip"],
                                   user_agent=entry.user_agent or source["user_agent"],
                                   correlation_id=entry.correlation_id or source["correlation_id"]))
        await self.s.flush()

    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[AdminAuditEntry], int]:
        stmt = select(AdminAuditModel).where(AdminAuditModel.tenant_id == self.tenant_id)
        if filters.get("target_type"):
            stmt = stmt.where(AdminAuditModel.target_type == filters["target_type"])
        if filters.get("action"):
            stmt = stmt.where(AdminAuditModel.action == filters["action"])
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self.s.scalars(stmt.order_by(AdminAuditModel.created_at.desc()).offset(offset).limit(limit))
        return [AdminAuditEntry(tenant_id=m.tenant_id, action=m.action, target_type=m.target_type,
                                target_id=m.target_id, actor_id=m.actor_id, actor_email=m.actor_email,
                                details=m.details or {}, audit_id=m.audit_id, created_at=m.created_at,
                                source_ip=m.source_ip, user_agent=m.user_agent, correlation_id=m.correlation_id)
                for m in rows], int(total or 0)
