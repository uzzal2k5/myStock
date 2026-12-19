"""DTOs for /api/v1/vault (API ICD section 4).

Passwords are never part of a list/get response. Usernames are replaced by a mask for people whose
role may not see them (Tenant Users): the real value never leaves the server for them."""

from __future__ import annotations

import uuid
from datetime import datetime

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.audit_action import AuditAction, CredentialType, LinkedAssetType


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CredentialCreate(In):
    title: str = Field(min_length=1, max_length=255)
    target_url: str | None = Field(default=None, max_length=2048)
    username: str | None = Field(default=None, max_length=255)
    password: str = Field(min_length=1, max_length=8192)
    linked_asset_type: LinkedAssetType | None = None
    linked_asset_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=4000)
    credential_type: CredentialType = CredentialType.PRIVATE
    share_with: list[uuid.UUID] = Field(default_factory=list, max_length=50)


class CredentialUpdate(In):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    target_url: str | None = Field(default=None, max_length=2048)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, min_length=1, max_length=8192)
    linked_asset_type: LinkedAssetType | None = None
    linked_asset_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=4000)
    credential_type: CredentialType | None = None


class ShareRequest(In):
    user_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)


class ShareEntry(BaseModel):
    user_id: uuid.UUID
    name: str | None
    shared_by: uuid.UUID
    shared_at: datetime


class CredentialAccess(BaseModel):
    """What the caller may do with this credential (the API enforces the same rules)."""
    can_reveal: bool
    can_copy: bool
    can_edit: bool
    can_delete: bool
    can_share: bool


class CredentialResponse(BaseModel):
    vault_id: uuid.UUID
    tenant_id: uuid.UUID
    title: str
    target_url: str | None
    username: str | None
    username_masked: bool
    password_masked: str
    credential_type: CredentialType
    linked_asset_type: str | None
    linked_asset_id: uuid.UUID | None
    notes: str | None
    encryption_key_id: str
    created_by: uuid.UUID
    is_owner: bool
    shared_with_me: bool
    shared_with: list[ShareEntry]
    access: CredentialAccess
    created_at: datetime
    updated_at: datetime


class CredentialPage(BaseModel):
    items: list[CredentialResponse]
    total: int
    page: int
    limit: int
    pages: int


class RevealRequest(In):
    reason: str = Field(min_length=5, max_length=1000)
    # "copy" is recorded as a password copy, "reveal" as showing it on screen.
    purpose: Literal["reveal", "copy"] = "reveal"


class Recipient(BaseModel):
    user_id: uuid.UUID
    name: str
    email: str


class RevealResponse(BaseModel):
    vault_id: uuid.UUID
    username: str | None
    password: str
    audit_event_id: uuid.UUID
    clipboard_ttl_seconds: int


class AuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    audit_event_id: uuid.UUID
    vault_id: uuid.UUID | None
    action: AuditAction
    actor_user_id: uuid.UUID
    actor_email: str | None
    credential_title: str | None
    subject_user_id: uuid.UUID | None
    ip_address: str | None
    user_agent: str | None
    reason: str | None
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditEventResponse]
    total: int
    page: int
    limit: int
    pages: int
