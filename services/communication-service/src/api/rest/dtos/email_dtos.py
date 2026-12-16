"""DTOs for /api/v1/communications (API ICD section 7)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from ....domain.value_objects.email_enums import LinkedModule


class EmailSendResponse(BaseModel):
    email_id: uuid.UUID
    direction: str
    status: str
    subject: str
    linked_module: str | None
    linked_record_id: uuid.UUID | None
    sent_received_at: datetime


class AttachmentOut(BaseModel):
    file_id: str
    original_name: str
    content_type: str
    size_bytes: int


class EmailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    email_id: uuid.UUID
    tenant_id: uuid.UUID
    direction: str
    status: str
    category: str
    sender: str
    recipients: list[str]
    cc: list[str]
    subject: str
    body_text: str | None
    body_html: str | None
    attachments: list[AttachmentOut]
    message_id: str | None
    in_reply_to: str | None
    linked_module: str | None
    linked_record_id: uuid.UUID | None
    error: str | None
    sent_received_at: datetime


class EmailPage(BaseModel):
    items: list[EmailResponse]
    total: int
    page: int
    limit: int
    pages: int


class LinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    linked_module: LinkedModule | None = None
    linked_record_id: uuid.UUID | None = None


class SyncInboxResponse(BaseModel):
    fetched: int
    stored: int
    duplicates: int
    synced_at: int


class AlertRunResponse(BaseModel):
    tenants: int
    digests_sent: int
