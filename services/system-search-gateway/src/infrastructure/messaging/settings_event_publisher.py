from __future__ import annotations

import uuid

from event_bus import EventPublisher, Topics


class RedisSettingsEvents:
    def __init__(self, publisher: EventPublisher):
        self.publisher = publisher

    async def settings_changed(self, tenant_id: uuid.UUID, category: str, key: str) -> None:
        await self.publisher.publish(Topics.SETTINGS_CHANGED, str(tenant_id), {"category": category, "config_key": key})
