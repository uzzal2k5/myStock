from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class CredentialRevealed:
    tenant_id: uuid.UUID
    vault_id: uuid.UUID
    actor_user_id: uuid.UUID
    audit_event_id: uuid.UUID
