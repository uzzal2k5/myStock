"""Redis-backed dashboard counters.

Other services own their counters (``tenant:{tid}:counts:{metric}``); this adapter reads all of them
in a single pipeline. Upcoming meetings use a sorted set scored by start time so the count is
always exact without background jobs.
"""

from __future__ import annotations

import time
import uuid

from redis.asyncio import Redis

from ...domain.entities.meeting import Meeting
from ...domain.value_objects.task_enums import COUNTER_KEYS, DASHBOARD_METRICS


def _key(tenant_id, metric: str) -> str:
    return f"tenant:{tenant_id}:counts:{COUNTER_KEYS.get(metric, metric)}"


def _schedule_key(tenant_id) -> str:
    return f"tenant:{tenant_id}:meetings:schedule"


class RedisOperationsCounters:
    def __init__(self, redis: Redis):
        self.redis = redis

    async def set_pending_tasks(self, tenant_id: uuid.UUID, value: int) -> None:
        await self.redis.set(_key(tenant_id, "pending_tasks"), value)

    async def schedule_meeting(self, meeting: Meeting) -> None:
        await self.redis.zadd(_schedule_key(meeting.tenant_id),
                              {str(meeting.meeting_id): meeting.scheduled_at.timestamp()})

    async def summary(self, tenant_id: uuid.UUID, window_days: int) -> dict[str, int]:
        now = time.time()
        pipe = self.redis.pipeline(transaction=False)
        metrics = [m for m in DASHBOARD_METRICS if m != "upcoming_meetings"]
        for metric in metrics:
            pipe.get(_key(tenant_id, metric))
        pipe.zcount(_schedule_key(tenant_id), now, now + window_days * 86400)
        pipe.zremrangebyscore(_schedule_key(tenant_id), "-inf", now - 86400)  # housekeeping
        values = await pipe.execute()
        out = {m: max(int(v or 0), 0) for m, v in zip(metrics, values[: len(metrics)])}
        out["upcoming_meetings"] = int(values[len(metrics)])
        return {m: out[m] for m in DASHBOARD_METRICS}
