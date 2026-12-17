from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from typing import Any

from app.models.email import EmailRecord
from app.models.inquiry import VendorInquiry
from app.models.notification import Notification


class EmailRepository(ABC):
    @abstractmethod
    async def add(self, email: EmailRecord) -> None: ...

    @abstractmethod
    async def get(self, email_id: uuid.UUID) -> EmailRecord | None: ...

    @abstractmethod
    async def update(self, email: EmailRecord) -> None: ...

    @abstractmethod
    async def get_by_message_ids(self, message_ids: list[str]) -> list[EmailRecord]: ...

    @abstractmethod
    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[EmailRecord], int]: ...


class NotificationRepository(ABC):
    @abstractmethod
    async def add(self, n: Notification) -> None: ...

    @abstractmethod
    async def list(self, user_id: uuid.UUID, offset: int, limit: int,
                   unread_only: bool) -> tuple[list[Notification], int, int]:
        """(page, total matching, unread count) of the user's visible notifications, newest first."""

    @abstractmethod
    async def unread_count(self, user_id: uuid.UUID) -> int: ...

    @abstractmethod
    async def set_read(self, user_id: uuid.UUID, ids: list[uuid.UUID] | None, read: bool) -> int: ...

    @abstractmethod
    async def dismiss(self, user_id: uuid.UUID, ids: list[uuid.UUID] | None, read_only: bool = False) -> int: ...


class InquiryRepository(ABC):
    @abstractmethod
    async def add(self, inquiry: VendorInquiry) -> None: ...


class CommunicationUnitOfWork(ABC):
    emails: EmailRepository
    notifications: NotificationRepository
    inquiries: InquiryRepository

    async def __aenter__(self) -> "CommunicationUnitOfWork":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None
