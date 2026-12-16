"""Real-time dashboard: one Redis pipeline round-trip for all 13 metrics (NFR: <100 ms)."""

from __future__ import annotations

import uuid

from app.services.ports import OperationsCounters


class DashboardSummary:
    def __init__(self, counters: OperationsCounters, window_days: int):
        self.counters = counters
        self.window_days = window_days

    async def execute(self, tenant_id: uuid.UUID) -> dict[str, int]:
        return await self.counters.summary(tenant_id, self.window_days)
