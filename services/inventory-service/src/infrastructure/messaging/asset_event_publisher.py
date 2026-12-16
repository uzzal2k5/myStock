"""Publishes ``asset.changed`` events consumed by the search indexer."""

from __future__ import annotations

from event_bus import EventPublisher, Topics

from ...domain.entities.assets import Asset


class RedisAssetEventPublisher:
    def __init__(self, publisher: EventPublisher):
        self.publisher = publisher

    async def asset_upserted(self, asset: Asset) -> None:
        await self.publisher.publish(Topics.ASSET_CHANGED, str(asset.tenant_id), {
            "module": asset.MODULE, "record_id": str(asset.id), "action": "upsert", **asset.search_document()})

    async def asset_deleted(self, asset: Asset) -> None:
        await self.publisher.publish(Topics.ASSET_CHANGED, str(asset.tenant_id), {
            "module": asset.MODULE, "record_id": str(asset.id), "action": "delete"})
