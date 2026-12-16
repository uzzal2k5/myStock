"""Recompute dashboard counters from the database (drift repair after restores/outages)."""

from __future__ import annotations

import uuid
from typing import Callable

from redis.asyncio import Redis

from ...domain.repositories.interfaces import InventoryUnitOfWork
from ...domain.value_objects import counter_metric as cm


class ReconcileCounters:
    def __init__(self, uow_factory: Callable[[uuid.UUID], InventoryUnitOfWork], redis: Redis):
        self.uow_factory = uow_factory
        self.redis = redis

    async def execute(self, tenant_id: uuid.UUID) -> dict[str, int]:
        async with self.uow_factory(tenant_id) as uow:
            vms = sum((await uow.vms.count_by("status")).values())
            hw = await uow.hardware.count_by("category")
            lic = await uow.licenses.count_by("item_type")
            dom = await uow.domains.count_by("record_type")
        counts = {
            cm.VMS: vms,
            cm.LAPTOPS: hw.get("laptop", 0),
            cm.HARDWARE: sum(v for k, v in hw.items() if k != "laptop"),
            cm.LICENSES: lic.get("license", 0),
            cm.SUBSCRIPTIONS: lic.get("subscription", 0),
            cm.DOMAINS: dom.get("domain", 0),
            cm.SSL_CERTIFICATES: dom.get("ssl_tls", 0),
        }
        pipe = self.redis.pipeline(transaction=True)
        for metric, value in counts.items():
            pipe.set(cm.counter_key(tenant_id, metric), value)
        await pipe.execute()
        return counts
