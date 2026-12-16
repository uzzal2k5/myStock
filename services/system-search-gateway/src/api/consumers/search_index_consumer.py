"""Inbound async listener: ``asset.changed`` events -> Elasticsearch index upserts/deletes."""

from __future__ import annotations

from event_bus import Event, EventConsumer, Topics

from ...application.use_cases.global_search import SearchIndexer


def register(consumer: EventConsumer, indexer: SearchIndexer) -> None:
    async def handle(event: Event) -> None:
        await indexer.handle(event.tenant_id, event.payload)

    consumer.subscribe(Topics.ASSET_CHANGED, handle)
