from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol


class VaultEventPublisher(Protocol):
    async def credential_revealed(self, tenant_id: uuid.UUID, vault_id: uuid.UUID, actor: uuid.UUID,
                                  audit_event_id: uuid.UUID) -> None: ...


class CounterStore(Protocol):
    async def adjust(self, tenant_id: uuid.UUID, delta: int) -> None: ...


class RateLimiter(Protocol):
    async def hit(self, key: str, limit: int, window_seconds: int) -> bool: ...


@dataclass(frozen=True)
class Person:
    user_id: uuid.UUID
    name: str
    email: str


class PeopleDirectory(Protocol):
    """Active people of a tenant (Identity Service internal directory)."""

    async def list_people(self, tenant_id: uuid.UUID, q: str | None) -> list[Person]: ...

    async def get_person(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> Person | None: ...
