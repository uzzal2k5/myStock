"""Standardized async event bus on Redis Streams.

Event envelope (see contracts/events/*.schema.json):

    {"event_id", "event_type", "tenant_id", "occurred_at", "source", "payload"}
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from redis.asyncio import Redis
from redis.exceptions import ResponseError, TimeoutError as RedisTimeoutError

logger = logging.getLogger("event_bus")

STREAM_PREFIX = "events:"


class Topics:
    ASSET_CHANGED = "asset.changed"            # inventory/procurement/comms -> search indexer
    TASK_ASSIGNED = "task.assigned"            # operations -> communication (SMTP)
    CREDENTIAL_REVEALED = "credential.revealed"  # vault -> audit consumers
    SETTINGS_CHANGED = "settings.changed"      # system -> cache listeners


@dataclass
class Event:
    event_type: str
    tenant_id: str
    payload: dict[str, Any]
    source: str
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    occurred_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_fields(self) -> dict[str, str]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "tenant_id": self.tenant_id,
            "occurred_at": self.occurred_at,
            "source": self.source,
            "payload": json.dumps(self.payload, default=str),
        }

    @classmethod
    def from_fields(cls, fields: dict[Any, Any]) -> "Event":
        f = {(k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
             for k, v in fields.items()}
        return cls(
            event_id=f["event_id"],
            event_type=f["event_type"],
            tenant_id=f["tenant_id"],
            occurred_at=f["occurred_at"],
            source=f["source"],
            payload=json.loads(f.get("payload") or "{}"),
        )


class EventPublisher:
    def __init__(self, redis: Redis, source: str, maxlen: int = 100_000):
        self.redis = redis
        self.source = source
        self.maxlen = maxlen

    async def publish(self, event_type: str, tenant_id: str, payload: dict[str, Any]) -> str:
        event = Event(event_type=event_type, tenant_id=str(tenant_id), payload=payload, source=self.source)
        await self.redis.xadd(STREAM_PREFIX + event_type, event.to_fields(), maxlen=self.maxlen, approximate=True)
        return event.event_id


Handler = Callable[[Event], Awaitable[None]]


class EventConsumer:
    """Consumer-group reader with at-least-once delivery. Handlers must be idempotent."""

    def __init__(self, redis: Redis, group: str, consumer_name: str):
        self.redis = redis
        self.group = group
        self.consumer_name = consumer_name
        self.handlers: dict[str, Handler] = {}
        self._stopping = asyncio.Event()

    def subscribe(self, event_type: str, handler: Handler) -> None:
        self.handlers[STREAM_PREFIX + event_type] = handler

    async def _ensure_groups(self) -> None:
        for stream in self.handlers:
            try:
                await self.redis.xgroup_create(stream, self.group, id="0", mkstream=True)
            except ResponseError as exc:
                if "BUSYGROUP" not in str(exc):
                    raise

    async def poll_once(self, block_ms: int = 2000, count: int = 50) -> int:
        # block_ms must stay below the client's socket_timeout (redis-py 8 defaults to 5s),
        # otherwise every idle poll ends in a read timeout.
        await self._ensure_groups()
        streams = {s: ">" for s in self.handlers}
        try:
            resp = await self.redis.xreadgroup(self.group, self.consumer_name, streams, count=count, block=block_ms)
        except RedisTimeoutError:
            return 0  # idle stream; not an error
        handled = 0
        for stream, messages in resp or []:
            stream_name = stream.decode() if isinstance(stream, bytes) else stream
            handler = self.handlers[stream_name]
            for msg_id, fields in messages:
                try:
                    await handler(Event.from_fields(fields))
                    await self.redis.xack(stream_name, self.group, msg_id)
                    handled += 1
                except Exception:  # leave un-acked for redelivery
                    logger.exception("event_handler_failed", extra={"stream": stream_name})
        return handled

    async def run_forever(self) -> None:
        while not self._stopping.is_set():
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("event_consumer_poll_failed")
                await asyncio.sleep(2)

    def stop(self) -> None:
        self._stopping.set()


__all__ = ["Event", "EventConsumer", "EventPublisher", "STREAM_PREFIX", "Topics"]
