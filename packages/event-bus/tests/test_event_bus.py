import fakeredis.aioredis

from event_bus import EventConsumer, EventPublisher


async def test_publish_consume_ack_and_retry():
    redis = fakeredis.aioredis.FakeRedis()
    pub = EventPublisher(redis, "svc")
    seen, fail = [], {"once": True}

    async def handler(event):
        if fail["once"]:
            fail["once"] = False
            raise RuntimeError("transient")
        seen.append(event)

    consumer = EventConsumer(redis, "g", "c1")
    consumer.subscribe("thing.happened", handler)
    await pub.publish("thing.happened", "t1", {"a": 1})
    assert await consumer.poll_once(block_ms=10) == 0  # failed -> not acked
    pending = await redis.xpending("events:thing.happened", "g")
    assert pending["pending"] == 1
    await pub.publish("thing.happened", "t1", {"a": 2})
    assert await consumer.poll_once(block_ms=10) == 1
    assert seen[0].payload == {"a": 2} and seen[0].tenant_id == "t1" and seen[0].source == "svc"


async def test_idle_read_timeout_is_not_an_error(monkeypatch):
    from redis.exceptions import TimeoutError as RedisTimeoutError

    redis = fakeredis.aioredis.FakeRedis()
    consumer = EventConsumer(redis, "g", "c1")

    async def handler(event):
        raise AssertionError("not called")

    consumer.subscribe("thing.happened", handler)

    async def timeout(*args, **kwargs):
        raise RedisTimeoutError("Timeout reading from redis:6379")

    monkeypatch.setattr(redis, "xreadgroup", timeout)
    assert await consumer.poll_once() == 0
