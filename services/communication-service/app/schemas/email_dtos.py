"""DTOs for /api/v1/communications (API ICD section 7)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.email_enums import LinkedModule
from app.models.inquiry import InquiryService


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


class NotificationResponse(BaseModel):
    notification_id: uuid.UUID
    category: str
    severity: str
    title: str
    body: str | None
    link: str | None
    is_read: bool
    read_at: datetime | None
    created_at: datetime


class NotificationPage(BaseModel):
    items: list[NotificationResponse]
    total: int
    unread: int
    page: int
    limit: int
    pages: int


class UnreadCountResponse(BaseModel):
    unread: int


class NotificationIdsRequest(BaseModel):
    """Notifications to change; omit ids (or send null) for all of the caller's visible notifications."""

    ids: list[uuid.UUID] | None = Field(default=None, max_length=200)
    read_only: bool = Field(default=False, description="Dismiss only: hide only notifications already read")


class NotificationChangeResponse(BaseModel):
    changed: int
    unread: int


class InquiryRequest(BaseModel):
    """PipaOps Contact page form. Lengths match the vendor_inquiries columns."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    full_name: str = Field(..., min_length=2, max_length=120)
    organization: str = Field(..., min_length=2, max_length=160)
    email: EmailStr
    mobile: str | None = Field(None, max_length=40, pattern=r"^\+?[0-9][0-9 ()\-]{5,38}$")
    service: InquiryService
    subject: str = Field(..., min_length=3, max_length=200)
    message: str = Field(..., min_length=10, max_length=5000)

    @field_validator("full_name", "organization", "subject")
    @classmethod
    def single_line(cls, value: str) -> str:
        if any(c in value for c in "\r\n\t"):
            raise ValueError("must be a single line")
        return value

    @field_validator("mobile", mode="before")
    @classmethod
    def blank_mobile(cls, value: str | None) -> str | None:
        return value.strip() or None if isinstance(value, str) else value


class InquiryResponse(BaseModel):
    inquiry_id: uuid.UUID
    status: str
    emailed: bool
    created_at: datetime
