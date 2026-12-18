from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import StrEnum

from app.models.permission_matrix import PermissionMatrix

# Built-in permission sets created for every tenant.
TENANT_ADMIN_ROLE = "Tenant Administrator"
TENANT_USER_ROLE = "Tenant User"


class TenantRole(StrEnum):
    """Who a user is in the tenant (see tenant_auth.effective_permissions).

    * Tenant Administrators manage tenant-wide configuration (AD/LDAP/SSO, global SMTP, users,
      roles, audit log) and hold every permission.
    * Contributors add, edit and delete data in every module, without tenant administration;
      their role can add more ("explicitly authorized").
    * Tenant Users get their role's permissions (read-only by default) and can never reveal,
      add or change Vault credentials."""

    ADMIN = "tenant_admin"
    CONTRIBUTOR = "contributor"
    USER = "tenant_user"

    @property
    def label(self) -> str:
        return {TenantRole.ADMIN: "Tenant Administrator", TenantRole.CONTRIBUTOR: "Contributor"}.get(
            self, "Tenant User")


@dataclass
class Role:
    tenant_id: uuid.UUID
    name: str
    permissions: PermissionMatrix
    role_id: uuid.UUID = field(default_factory=uuid.uuid4)
    is_system: bool = False
