"""Post-commit: refresh open PR/PO dashboard counters and publish search index events."""

from __future__ import annotations

from event_bus import EventPublisher, Topics
from redis.asyncio import Redis

from ...domain.entities.procurement_record import ProcurementRecord


class RedisProcurementEffects:
    def __init__(self, redis: Redis, publisher: EventPublisher):
        self.redis = redis
        self.publisher = publisher

    async def record_changed(self, record: ProcurementRecord, open_counts: dict[str, int]) -> None:
        pipe = self.redis.pipeline(transaction=True)
        for metric, value in open_counts.items():
            pipe.set(f"tenant:{record.tenant_id}:counts:{metric}", value)
        await pipe.execute()
        await self.publisher.publish(Topics.ASSET_CHANGED, str(record.tenant_id), {
            "module": "procurement_records", "record_id": str(record.pr_po_id), "action": "upsert",
            **record.search_document()})
