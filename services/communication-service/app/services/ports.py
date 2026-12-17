from __future__ import annotations

import uuid
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Protocol


class MailTransport(Protocol):
    async def sender_address(self, tenant_id: uuid.UUID, user_id: uuid.UUID | None = None) -> str: ...

    async def send(self, tenant_id: uuid.UUID, message: EmailMessage, user_id: uuid.UUID | None = None) -> None: ...


class MailboxReader(Protocol):
    async def fetch_unseen(self, tenant_id: uuid.UUID, limit: int) -> list[bytes]: ...


class AttachmentStorage(Protocol):
    async def save(self, tenant_id: uuid.UUID, stored_name: str, data: bytes) -> None: ...

    async def path_for(self, tenant_id: uuid.UUID, stored_name: str) -> Path: ...


class DirectoryClient(Protocol):
    async def active_tenant_ids(self) -> list[uuid.UUID]: ...

    async def user_email(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> str | None: ...

    async def active_users(self, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        """Active users of the tenant as {"user_id", "email"} (used to address in-app notifications)."""
        ...


class InventoryClient(Protocol):
    async def expiring(self, tenant_id: uuid.UUID, days: int) -> list[dict[str, Any]]: ...


class TenantSettings(Protocol):
    async def get_category(self, tenant_id: Any, category: str) -> dict[str, str]: ...


class EmailIndexer(Protocol):
    async def email_stored(self, record: Any) -> None: ...
