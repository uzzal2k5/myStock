"""Redis adapters: dashboard counter and fixed-window rate limiter."""

from __future__ import annotations

import uuid

from redis.asyncio import Redis


class RedisCredentialCounter:
    def __init__(self, redis: Redis):
        self.redis = redis

    async def adjust(self, tenant_id: uuid.UUID, delta: int) -> None:
        await self.redis.incrby(f"tenant:{tenant_id}:counts:credentials", delta)


class RedisRateLimiter:
    def __init__(self, redis: Redis):
        self.redis = redis

    async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        pipe = self.redis.pipeline(transaction=True)
        pipe.incr(key)
        pipe.expire(key, window_seconds, nx=True)
        count, _ = await pipe.execute()
        return int(count) <= limit
