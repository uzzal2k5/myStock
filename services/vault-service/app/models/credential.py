from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

MASK = "********"


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Credential:
    """A stored secret. Only ciphertext ever lives on this entity."""

    tenant_id: uuid.UUID
    title: str
    encrypted_password: str
    encrypted_data_key: str
    encryption_key_id: str
    created_by: uuid.UUID
    target_url: str | None = None
    username: str | None = None
    linked_asset_type: str | None = None
    linked_asset_id: uuid.UUID | None = None
    notes: str | None = None
    vault_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    @property
    def password_masked(self) -> str:
        return MASK

    def rotate(self, encrypted_password: str, encrypted_data_key: str, key_id: str) -> None:
        self.encrypted_password = encrypted_password
        self.encrypted_data_key = encrypted_data_key
        self.encryption_key_id = key_id
        self.updated_at = _now()


@dataclass
class AuditEvent:
    tenant_id: uuid.UUID
    vault_id: uuid.UUID
    action: str
    actor_user_id: uuid.UUID
    ip_address: str | None = None
    user_agent: str | None = None
    reason: str | None = None
    audit_event_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
