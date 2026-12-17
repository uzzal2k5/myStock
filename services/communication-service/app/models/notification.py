"""In-app notification shown in the notification bell (one per recipient user)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


class NotificationCategory(str, Enum):
    TASK = "task"
    EXPIRY = "expiry"
    PROCUREMENT = "procurement"
    SYSTEM = "system"
    GENERAL = "general"


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


def safe_link(link: str | None) -> str | None:
    """Only same-site paths ("/modules/tasks"): a notification can never send someone off-site."""
    if not link:
        return None
    link = link.strip()[:500]
    if not link.startswith("/") or link.startswith("//") or "\\" in link or any(c in link for c in "\r\n\t"):
        return None
    return link


@dataclass
class Notification:
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    title: str
    body: str | None = None
    category: str = NotificationCategory.GENERAL.value
    severity: str = Severity.INFO.value
    link: str | None = None
    is_read: bool = False
    read_at: datetime | None = None
    dismissed_at: datetime | None = None
    notification_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        self.title = (self.title or "").strip()[:250] or "Notification"
        self.link = safe_link(self.link)
