import uuid
from datetime import date, timedelta

from ..conftest import API, headers_with
from .test_inventory_api import CERT, LICENSE, VM


async def test_analytics_aggregates_only_the_callers_tenant(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    today = date.today()
    await client.post(f"{API}/vms", headers=h, json=VM)
    await client.post(f"{API}/vms", headers=h, json={**VM, "hostname": "old-vm", "status": "decommissioned"})
    await client.post(f"{API}/vms", headers=h, json={**VM, "hostname": "web-01", "status": "stopped",
                                                     "vcpu": 4, "ram_gb": 8, "storage_gb": 100})
    await client.post(f"{API}/licenses", headers=h, json={**LICENSE, "expiry_date": str(today + timedelta(days=10))})
    await client.post(f"{API}/licenses", headers=h, json={**LICENSE, "item_type": "license",
                                                          "product_name": "Adobe CC", "total_seats": 50,
                                                          "used_seats": 50, "expiry_date": None})
    await client.post(f"{API}/domains-certs", headers=h, json={
        **CERT, "issued_date": str(today - timedelta(days=30)), "expiry_date": str(today + timedelta(days=40))})
    hw = (await client.post(f"{API}/hardware", headers=h, json={
        "asset_tag": "A-1", "category": "laptop", "warranty_expiry": str(today + timedelta(days=3))})).json()
    await client.post(f"{API}/hardware", headers=h, json={"asset_tag": "A-2", "category": "server"})
    user = str(uuid.uuid4())
    await client.patch(f"{API}/hardware/{hw['hardware_id']}/assign", headers=h, json={"assigned_user_id": user})
    await client.patch(f"{API}/hardware/{hw['hardware_id']}/assign", headers=h, json={"assigned_user_id": None})
    await client.patch(f"{API}/hardware/{hw['hardware_id']}/assign", headers=h, json={"assigned_user_id": user})

    # Another tenant's data must never show up.
    other = await headers_with(env, uuid.uuid4(), ["vm:write"])
    await client.post(f"{API}/vms", headers=other, json=VM)

    resp = await client.get(f"{API}/analytics?months=6&activity_days=7", headers=h)
    assert resp.status_code == 200
    data = resp.json()
    assert data["vms"] == {"total": 3, "by_status": {"running": 1, "decommissioned": 1, "stopped": 1},
                           "vcpu": 20, "ram_gb": 72, "storage_gb": 1100}
    assert data["hardware"]["total"] == 2
    assert data["hardware"]["by_category"] == {"laptop": 1, "server": 1}
    assert data["hardware"]["by_status"] == {"assigned": 1, "in_stock": 1}
    lic = data["licenses"]
    assert lic["total"] == 2 and lic["by_type"] == {"subscription": 1, "license": 1}
    assert lic["seats_total"] == 300 and lic["seats_used"] == 268 and lic["utilization_pct"] == 89.3
    assert [t["product_name"] for t in lic["top"]] == ["Microsoft 365 E3", "Adobe CC"]
    assert lic["top"][1]["utilization_pct"] == 100.0
    assert data["domains"] == {"total": 1, "by_type": {"ssl_tls": 1}}

    timeline = data["expiry_timeline"]
    assert len(timeline) == 6 and timeline[0]["month"] == today.strftime("%Y-%m")
    assert sum(m["subscription"] for m in timeline) == 1
    assert sum(m["ssl_tls"] for m in timeline) == 1 and sum(m["warranty"] for m in timeline) == 1
    assert data["expiring_next_30_days"] == 2

    activity = data["assignment_activity"]
    assert len(activity) == 7 and activity[-1]["day"] == str(today)
    assert activity[-1]["assign"] == 2 and activity[-1]["unassign"] == 1


async def test_analytics_requires_inventory_read(client, env, tenant):
    tid = tenant["tenant_id"]
    h = await headers_with(env, tid, ["vm:read"])
    assert (await client.get(f"{API}/analytics", headers=h)).status_code == 403
    bad = await client.get(f"{API}/analytics?months=99", headers=tenant["headers"])
    assert bad.status_code == 422
