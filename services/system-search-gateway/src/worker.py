"""Search indexer worker: consumes ``asset.changed`` and maintains the Elasticsearch index.

    python -m src.worker
"""

from __future__ import annotations

import asyncio
import signal
import socket

from event_bus import EventConsumer
from platform_logger import configure_logging
from redis.asyncio import Redis

from .api.consumers.search_index_consumer import register
from .application.use_cases.global_search import SearchIndexer
from .config.settings import get_settings
from .main import build_search_index


async def main() -> None:  # pragma: no cover - process entry point
    settings = get_settings()
    configure_logging(f"{settings.service_name}-indexer", settings.log_level)
    redis = Redis.from_url(settings.redis_url)
    index = build_search_index(settings)
    while True:
        try:
            await index.ensure_index()
            break
        except Exception:
            await asyncio.sleep(5)
    consumer = EventConsumer(redis, group="search-indexer", consumer_name=socket.gethostname())
    register(consumer, SearchIndexer(index))
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, consumer.stop)
    await consumer.run_forever()
    await index.es.close()
    await redis.aclose()


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(main())
