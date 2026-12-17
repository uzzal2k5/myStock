from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.models.auth_provider import AuthProvider
from app.models.role import TenantRole


@dataclass
class User:
    tenant_id: uuid.UUID
    email: str
    auth_provider: AuthProvider
    full_name: str | None = None
    password_hash: str | None = None
    role_id: uuid.UUID | None = None
    is_active: bool = True
    tenant_role: TenantRole = TenantRole.USER
    user_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        self.email = self.email.strip().lower()
        self.auth_provider = AuthProvider(self.auth_provider)
        self.tenant_role = TenantRole(self.tenant_role)
        if self.auth_provider.is_federated and self.password_hash:
            raise ValueError("Federated (AD/LDAP/SSO) users cannot hold a local password")

    @property
    def is_tenant_admin(self) -> bool:
        return self.tenant_role is TenantRole.ADMIN

    def access_differs(self, *, is_active: bool | None, role_id: uuid.UUID | None,
                       tenant_role: TenantRole | None = None) -> bool:
        return (is_active is not None and is_active != self.is_active) or (
            role_id is not None and role_id != self.role_id
        ) or (tenant_role is not None and tenant_role != self.tenant_role)
