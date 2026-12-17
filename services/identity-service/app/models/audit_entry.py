from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class AdminAuditEntry:
    """One administrative change (user, role or tenant profile). Never updated or deleted."""

    tenant_id: uuid.UUID
    action: str  # e.g. user.created, user.tenant_role_changed, role.updated, tenant.renamed
    target_type: str  # user | role | tenant
    target_id: str | None
    actor_id: uuid.UUID | None = None
    actor_email: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    # Request source (browser IP, user agent, correlation ID); filled from the request when not given.
    source_ip: str | None = None
    user_agent: str | None = None
    correlation_id: str | None = None
    audit_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(frozen=True)
class Actor:
    """Who is making an administrative change (from the verified access token)."""

    user_id: uuid.UUID
    email: str | None = None
    is_tenant_admin: bool = False
