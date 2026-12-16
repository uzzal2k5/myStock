"""Publishes identity domain events to the platform event bus."""

from __future__ import annotations

import uuid

from event_bus import EventPublisher


class RedisIdentityEventPublisher:
    def __init__(self, publisher: EventPublisher):
        self.publisher = publisher

    async def tenant_onboarded(self, tenant_id: uuid.UUID, admin_user_id: uuid.UUID) -> None:
        await self.publisher.publish("tenant.onboarded", str(tenant_id), {"admin_user_id": str(admin_user_id)})

    async def user_access_changed(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
        await self.publisher.publish("user.access_changed", str(tenant_id), {"user_id": str(user_id)})
