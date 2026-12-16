from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class TenantOnboarded:
    tenant_id: uuid.UUID
    admin_user_id: uuid.UUID


@dataclass(frozen=True)
class UserAccessChanged:
    """Raised when a user's role or active flag changes: all their tokens must be revoked."""

    tenant_id: uuid.UUID
    user_id: uuid.UUID
