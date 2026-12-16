from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class ExpiryDigestSent:
    tenant_id: uuid.UUID
    email_id: uuid.UUID
    expiring_count: int
