from __future__ import annotations

import uuid
from typing import Protocol


class VaultEventPublisher(Protocol):
    async def credential_revealed(self, tenant_id: uuid.UUID, vault_id: uuid.UUID, actor: uuid.UUID,
                                  audit_event_id: uuid.UUID) -> None: ...


class CounterStore(Protocol):
    async def adjust(self, tenant_id: uuid.UUID, delta: int) -> None: ...


class RateLimiter(Protocol):
    async def hit(self, key: str, limit: int, window_seconds: int) -> bool: ...
