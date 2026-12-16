"""Post-commit side effects: atomic Redis dashboard counters + search indexing events."""

from __future__ import annotations

from typing import Protocol

from redis.asyncio import Redis

from ...domain.entities.assets import Asset
from ...domain.value_objects.counter_metric import counter_key


class AssetEventPublisher(Protocol):
    async def asset_upserted(self, asset: Asset) -> None: ...

    async def asset_deleted(self, asset: Asset) -> None: ...


class AssetSideEffects:
    def __init__(self, redis: Redis, publisher: AssetEventPublisher):
        self.redis = redis
        self.publisher = publisher

    async def created(self, assets: list[Asset]) -> None:
        if not assets:
            return
        pipe = self.redis.pipeline(transaction=True)
        for a in assets:
            pipe.incr(counter_key(a.tenant_id, a.counter_metric()))
        await pipe.execute()
        for a in assets:
            await self.publisher.asset_upserted(a)

    async def updated(self, previous_metric: str, asset: Asset) -> None:
        metric = asset.counter_metric()
        if metric != previous_metric:
            pipe = self.redis.pipeline(transaction=True)
            pipe.decr(counter_key(asset.tenant_id, previous_metric))
            pipe.incr(counter_key(asset.tenant_id, metric))
            await pipe.execute()
        await self.publisher.asset_upserted(asset)

    async def deleted(self, asset: Asset) -> None:
        await self.redis.decr(counter_key(asset.tenant_id, asset.counter_metric()))
        await self.publisher.asset_deleted(asset)
