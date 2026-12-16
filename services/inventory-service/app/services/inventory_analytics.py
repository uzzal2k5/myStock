"""Dashboard analytics: status/category breakdowns, seat utilisation, expiry timeline, assignment activity.

Every figure comes from the tenant's own rows (tenant session + RLS), aggregated in SQL where possible.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Callable

from app.services.repositories.interfaces import InventoryUnitOfWork

EXPIRY_KINDS = ("license", "subscription", "domain", "ssl_tls", "warranty")


def _add_months(d: date, months: int) -> date:
    index = d.year * 12 + d.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _pct(used: int, total: int) -> float:
    return round(100.0 * used / total, 1) if total else 0.0


class InventoryAnalytics:
    def __init__(self, uow_factory: Callable[[uuid.UUID], InventoryUnitOfWork], *, top_licenses: int = 8):
        self.uow_factory = uow_factory
        self.top_licenses = top_licenses

    async def execute(self, tenant_id: uuid.UUID, *, months: int = 12, activity_days: int = 30,
                      today: date | None = None) -> dict[str, Any]:
        start = today or date.today()
        horizon = _add_months(start, months)
        since = datetime.combine(start - timedelta(days=activity_days - 1), time.min, tzinfo=UTC)
        async with self.uow_factory(tenant_id) as uow:
            vm_status = await uow.vms.count_by("status")
            hw_status = await uow.hardware.count_by("status")
            hw_category = await uow.hardware.count_by("category")
            lic_type = await uow.licenses.count_by("item_type")
            dom_type = await uow.domains.count_by("record_type")
            capacity = await uow.analytics.vm_capacity()
            seats = await uow.analytics.seat_totals()
            top = await uow.analytics.license_seats(self.top_licenses)
            activity = await uow.analytics.assignment_activity(since)
            expiring = await uow.expiry.expiring_between(start, horizon - timedelta(days=1))

        timeline = []
        for i in range(months):
            month = _add_months(start, i)
            timeline.append({"month": month.strftime("%Y-%m"), **{k: 0 for k in EXPIRY_KINDS}})
        index = {row["month"]: row for row in timeline}
        for item in expiring:
            row = index.get(item.expiry_date.strftime("%Y-%m"))
            if row is not None and item.kind in row:
                row[item.kind] += 1

        days = {(start - timedelta(days=activity_days - 1 - i)): {"assign": 0, "unassign": 0}
                for i in range(activity_days)}
        for day, action, n in activity:
            if day in days:
                days[day][action] = days[day].get(action, 0) + n

        return {
            "generated_at": datetime.now(UTC),
            "vms": {"total": sum(vm_status.values()), "by_status": vm_status, **capacity},
            "hardware": {"total": sum(hw_status.values()), "by_status": hw_status, "by_category": hw_category},
            "licenses": {
                "total": sum(lic_type.values()), "by_type": lic_type,
                "seats_total": seats["total"], "seats_used": seats["used"],
                "utilization_pct": _pct(seats["used"], seats["total"]),
                "top": [{**t, "utilization_pct": _pct(t["used_seats"], t["total_seats"])} for t in top],
            },
            "domains": {"total": sum(dom_type.values()), "by_type": dom_type},
            "expiry_timeline": timeline,
            "expiring_next_30_days": sum(1 for i in expiring if i.days_remaining <= 30),
            "assignment_activity": [{"day": d, **v} for d, v in sorted(days.items())],
        }
