from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from ..value_objects.email_enums import Direction, EmailCategory, EmailStatus


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class EmailRecord:
    tenant_id: uuid.UUID
    direction: str
    sender: str
    subject: str
    recipients: list[str] = field(default_factory=list)
    cc: list[str] = field(default_factory=list)
    body_text: str | None = None
    body_html: str | None = None
    attachments: list[dict[str, Any]] = field(default_factory=list)
    message_id: str | None = None
    in_reply_to: str | None = None
    linked_module: str | None = None
    linked_record_id: uuid.UUID | None = None
    status: str = EmailStatus.QUEUED.value
    error: str | None = None
    category: str = EmailCategory.MANUAL.value
    created_by: uuid.UUID | None = None
    email_id: uuid.UUID = field(default_factory=uuid.uuid4)
    sent_received_at: datetime = field(default_factory=_now)
    created_at: datetime = field(default_factory=_now)

    def __post_init__(self) -> None:
        Direction(self.direction)
        EmailStatus(self.status)
        EmailCategory(self.category)

    def link(self, module: str | None, record_id: uuid.UUID | None) -> None:
        if (module is None) != (record_id is None):
            raise ValueError("linked_module and linked_record_id must be set together")
        self.linked_module = module
        self.linked_record_id = record_id

    def mark_sent(self) -> None:
        self.status = EmailStatus.SENT.value
        self.sent_received_at = _now()

    def mark_failed(self, error: str) -> None:
        self.status = EmailStatus.FAILED.value
        self.error = error[:2000]
