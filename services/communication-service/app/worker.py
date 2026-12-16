"""Async worker: task-assignment email consumer + scheduled expiration alert scan.

    python -m app.worker
"""

from __future__ import annotations

import asyncio
import logging
import signal
import socket

from event_bus import EventConsumer
from platform_logger import configure_logging
from redis.asyncio import Redis
from tenant_db import Database

from app.services.consumers.task_assigned_consumer import register
from app.core.settings import get_settings
from app.main import build_container

logger = logging.getLogger("communication-worker")


async def alert_loop(container, interval: int, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            result = await container.alert_worker().run_once()
            logger.info("expiry_alert_run", extra=result)
        except Exception:
            logger.exception("expiry_alert_run_failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass


async def main() -> None:  # pragma: no cover - process entry point
    settings = get_settings()
    configure_logging(f"{settings.service_name}-worker", settings.log_level)
    redis = Redis.from_url(settings.redis_url)
    db = Database(settings.database_url)
    container = build_container(settings, redis, db)
    consumer = EventConsumer(redis, group="communication-service", consumer_name=socket.gethostname())
    register(consumer, container.task_notifier, redis)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda: (stop.set(), consumer.stop()))
    await asyncio.gather(consumer.run_forever(), alert_loop(container, settings.alert_interval_seconds, stop))
    await db.dispose()
    await redis.aclose()


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(main())
