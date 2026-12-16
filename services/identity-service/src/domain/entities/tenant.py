from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

SUBDOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


@dataclass
class Tenant:
    name: str
    subdomain: str
    tenant_id: uuid.UUID = field(default_factory=uuid.uuid4)
    status: str = "active"
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        self.subdomain = self.subdomain.lower()
        if not SUBDOMAIN_RE.match(self.subdomain):
            raise ValueError("subdomain must be 1-63 lowercase letters, digits or hyphens")

    @property
    def is_active(self) -> bool:
        return self.status == "active"
