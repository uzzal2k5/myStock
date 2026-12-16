from __future__ import annotations

import uuid

from event_bus import EventPublisher, Topics


class RedisVaultEventPublisher:
    def __init__(self, publisher: EventPublisher):
        self.publisher = publisher

    async def credential_revealed(self, tenant_id: uuid.UUID, vault_id: uuid.UUID, actor: uuid.UUID,
                                  audit_event_id: uuid.UUID) -> None:
        await self.publisher.publish(Topics.CREDENTIAL_REVEALED, str(tenant_id), {
            "vault_id": str(vault_id), "actor_user_id": str(actor), "audit_event_id": str(audit_event_id)})
