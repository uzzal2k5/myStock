from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True)
class Actor:
    """Who is changing configuration (from the verified access token)."""

    user_id: uuid.UUID
    email: str | None = None
    is_tenant_admin: bool = False


@dataclass
class ConfigAuditEntry:
    """One configuration change. ``changes`` maps key -> {"from": old, "to": new}; secrets show
    ``"(secret changed)"`` instead of values. Never updated or deleted."""

    tenant_id: uuid.UUID
    action: str  # settings.updated | settings.deleted | user_smtp.updated | user_smtp.deleted
    category: str
    changes: dict[str, Any]
    actor_id: uuid.UUID | None = None
    actor_email: str | None = None
    # Request source (browser IP, user agent, correlation ID); filled from the request when not given.
    source_ip: str | None = None
    user_agent: str | None = None
    correlation_id: str | None = None
    audit_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
