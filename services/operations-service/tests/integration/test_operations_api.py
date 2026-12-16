import json
import uuid
from datetime import datetime, timedelta, timezone

from ..conftest import API, headers_with


async def test_dashboard_reads_all_counters(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    seed = {"vms": 148, "hardware": 82, "laptops": 310, "licenses": 44, "subscriptions": 29, "domains": 19,
            "ssl_certificates": 36, "credentials": 215, "open_prs": 4, "open_pos": 7, "expiring_30d": 5}
    for k, v in seed.items():
        await env.redis.set(f"tenant:{tid}:counts:{k}", v)
    now = datetime.now(timezone.utc)
    for delta in (1, 2, 3, 30):
        await client.post(f"{API}/meetings", headers=h, json={"title": f"m{delta}",
                                                              "scheduled_at": (now + timedelta(days=delta)).isoformat()})
    await client.post(f"{API}/tasks", headers=h, json={"title": "t"})
    summary = (await client.get(f"{API}/dashboard/summary", headers=h)).json()
    assert summary == {"vms": 148, "hardware": 82, "laptops": 310, "licenses": 44, "subscriptions": 29,
                       "domains": 19, "ssl_certificates": 36, "credentials": 215, "open_prs": 4, "open_pos": 7,
                       "pending_tasks": 1, "upcoming_meetings": 3, "expiring_within_30_days": 5}
    other = await headers_with(env, uuid.uuid4(), ["dashboard:read"])
    assert (await client.get(f"{API}/dashboard/summary", headers=other)).json()["vms"] == 0


async def test_task_create_notifies_and_updates(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    assignee = "22222222-3333-4444-5555-666666666666"
    resp = await client.post(f"{API}/tasks", headers=h, json={
        "title": "Renew wildcard SSL certificate for *.acme.com",
        "description": "Generate CSR on load balancer and upload new DigiCert bundle before Jan 5.",
        "assigned_to": assignee, "priority": "high", "status": "open", "due_date": "2026-12-28T17:00:00Z"})
    assert resp.status_code == 201
    task = resp.json()
    assert task["notification_dispatched"] is True and task["priority"] == "high"
    events = [e for e in await env.redis.xrange("events:task.assigned") if e[1][b"tenant_id"] == str(tid).encode()]
    assert json.loads(events[-1][1][b"payload"])["assigned_to"] == assignee

    done = await client.patch(f"{API}/tasks/{task['task_id']}", headers=h, json={"status": "done"})
    assert done.json()["completed_at"] and done.json()["notification_dispatched"] is False
    assert int(await env.redis.get(f"tenant:{tid}:counts:pending_tasks")) == 0
    reassigned = await client.patch(f"{API}/tasks/{task['task_id']}", headers=h,
                                    json={"assigned_to": str(uuid.uuid4()), "status": "open"})
    assert reassigned.json()["notification_dispatched"] is True and reassigned.json()["completed_at"] is None
    listing = (await client.get(f"{API}/tasks?priority=high&q=wildcard", headers=h)).json()
    assert listing["total"] == 1
    assert (await client.get(f"{API}/tasks/{uuid.uuid4()}", headers=h)).status_code == 404
    unassigned = (await client.post(f"{API}/tasks", headers=h, json={"title": "no owner"})).json()
    assert unassigned["notification_dispatched"] is False


async def test_meeting_action_items_sync_to_tasks(client, env, tenant):
    """TC-FUNC-08: 2 action items -> 2 tasks + notifications; re-sync is idempotent."""
    h, tid = tenant["headers"], tenant["tenant_id"]
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    meeting = (await client.post(f"{API}/meetings", headers=h, json={
        "title": "Weekly infra sync", "scheduled_at": "2026-12-18T09:00:00Z", "attendees": [a, b],
        "agenda": "SSL renewals", "action_items": [
            {"title": "Renew cert", "assigned_to": a, "priority": "high"},
            {"title": "Order laptops", "assigned_to": b}]})).json()
    assert len(meeting["action_items"]) == 2
    before = len(await env.redis.xrange("events:task.assigned"))
    sync = (await client.post(f"{API}/meetings/{meeting['meeting_id']}/sync-tasks", headers=h)).json()
    assert sync["created_tasks"] == 2 and sync["notifications_dispatched"] == 2
    assert len(await env.redis.xrange("events:task.assigned")) == before + 2
    again = (await client.post(f"{API}/meetings/{meeting['meeting_id']}/sync-tasks", headers=h)).json()
    assert again["created_tasks"] == 0
    detail = (await client.get(f"{API}/meetings/{meeting['meeting_id']}", headers=h)).json()
    assert all(i["task_id"] for i in detail["action_items"])
    tasks = (await client.get(f"{API}/tasks", headers=h)).json()
    assert {t["source_meeting_id"] for t in tasks["items"]} == {meeting["meeting_id"]}

    # editing the meeting keeps existing task links and adds new unsynced items
    items = detail["action_items"] + [{"title": "Patch firewall"}]
    items = [{k: v for k, v in i.items() if k != "task_id"} for i in items]
    upd = (await client.patch(f"{API}/meetings/{meeting['meeting_id']}", headers=h,
                              json={"action_items": items, "notes": "minutes"})).json()
    assert sum(1 for i in upd["action_items"] if i["task_id"]) == 2
    third = (await client.post(f"{API}/meetings/{meeting['meeting_id']}/sync-tasks", headers=h)).json()
    assert third["created_tasks"] == 1 and third["notifications_dispatched"] == 0
    assert (await client.get(f"{API}/meetings?q=infra", headers=h)).json()["total"] == 1


async def test_rbac(client, env, tenant):
    ro = await headers_with(env, tenant["tenant_id"], ["tasks:read", "meetings:read"])
    assert (await client.post(f"{API}/tasks", headers=ro, json={"title": "x"})).status_code == 403
    assert (await client.get(f"{API}/dashboard/summary", headers=ro)).status_code == 403
    assert (await client.get(f"{API}/tasks", headers=ro)).status_code == 200
