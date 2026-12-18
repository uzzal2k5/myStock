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
    credential_type: str = "global"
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
class CredentialShare:
    """A credential shared with one person of the same tenant."""

    tenant_id: uuid.UUID
    vault_id: uuid.UUID
    user_id: uuid.UUID
    shared_by: uuid.UUID
    user_label: str | None = None  # name or email at the time of sharing, for display only
    created_at: datetime = field(default_factory=_now)


@dataclass
class AuditEvent:
    """Never holds a password, username or any other secret value."""

    tenant_id: uuid.UUID
    vault_id: uuid.UUID | None
    action: str
    actor_user_id: uuid.UUID
    ip_address: str | None = None
    user_agent: str | None = None
    reason: str | None = None
    subject_user_id: uuid.UUID | None = None  # the person a share/unshare was about
    actor_email: str | None = None
    credential_title: str | None = None  # kept so the log still reads well after a delete
    audit_event_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
