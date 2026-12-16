from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from typing import Any

from app.models.email import EmailRecord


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


class CommunicationUnitOfWork(ABC):
    emails: EmailRepository

    async def __aenter__(self) -> "CommunicationUnitOfWork":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None
