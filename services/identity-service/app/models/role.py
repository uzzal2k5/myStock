from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import StrEnum

from app.models.permission_matrix import PermissionMatrix

# Built-in permission sets created for every tenant.
TENANT_ADMIN_ROLE = "Tenant Administrator"
TENANT_USER_ROLE = "Tenant User"


class TenantRole(StrEnum):
    """Who a user is in the tenant. Only Tenant Administrators manage tenant-wide configuration
    (AD/LDAP/SSO, global SMTP, tenant roles, audit log); Tenant Users get their role's permissions."""

    ADMIN = "tenant_admin"
    USER = "tenant_user"

    @property
    def label(self) -> str:
        return "Tenant Administrator" if self is TenantRole.ADMIN else "Tenant User"


@dataclass
class Role:
    tenant_id: uuid.UUID
    name: str
    permissions: PermissionMatrix
    role_id: uuid.UUID = field(default_factory=uuid.uuid4)
    is_system: bool = False
