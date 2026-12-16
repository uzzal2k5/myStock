from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from ..value_objects.permission_matrix import PermissionMatrix

TENANT_ADMIN_ROLE = "Tenant_Admin"
READ_ONLY_ROLE = "Read_Only"


@dataclass
class Role:
    tenant_id: uuid.UUID
    name: str
    permissions: PermissionMatrix
    role_id: uuid.UUID = field(default_factory=uuid.uuid4)
    is_system: bool = False
