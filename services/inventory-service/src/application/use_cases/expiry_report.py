"""Licenses, subscriptions, domains, SSL certificates and warranties expiring within N days."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Callable

from ...domain.entities.assets import ExpiringItem
from ...domain.repositories.interfaces import InventoryUnitOfWork


class ExpiryReport:
    def __init__(self, uow_factory: Callable[[uuid.UUID], InventoryUnitOfWork]):
        self.uow_factory = uow_factory

    async def execute(self, tenant_id: uuid.UUID, days: int, today: date | None = None) -> list[ExpiringItem]:
        start = today or date.today()
        async with self.uow_factory(tenant_id) as uow:
            items = await uow.expiry.expiring_between(start, start + timedelta(days=days))
        return sorted(items, key=lambda i: (i.expiry_date, i.title))
