"""Notification bell: per-user list, unread count, read/unread, dismiss; fed by task and expiry events."""

import uuid

from tenant_auth.testing import make_auth_headers

from ..conftest import API, expiring_item


async def _user(env, tid, uid=None):
    uid = uid or uuid.uuid4()
    return uid, await make_auth_headers(env.tokens, env.redis, tenant_id=tid, user_id=uid, permissions=[])


async def test_bell_lifecycle_and_isolation(client, env, tenant):
    tid = tenant["tenant_id"]
    me, h = await _user(env, tid)
    other, h_other = await _user(env, tid)
    center = env.app.state.container.notification_center()
    await center.notify(tid, [me, me], "First", body="b1", link="/modules/tasks")
    await center.notify(tid, [me], "Second", severity="warning", link="https://evil.example/phish")
    await center.notify(tid, [other], "Not yours")

    page = (await client.get(f"{API}/notifications", headers=h)).json()
    assert page["total"] == 2 and page["unread"] == 2
    assert [i["title"] for i in page["items"]] == ["Second", "First"]
    assert page["items"][0]["link"] is None  # off-site links are dropped
    assert page["items"][1]["link"] == "/modules/tasks"
    assert (await client.get(f"{API}/notifications/unread-count", headers=h)).json() == {"unread": 2}

    first = page["items"][1]["notification_id"]
    r = await client.post(f"{API}/notifications/read", headers=h, json={"ids": [first]})
    assert r.json() == {"changed": 1, "unread": 1}
    unread = (await client.get(f"{API}/notifications?unread_only=true", headers=h)).json()
    assert [i["title"] for i in unread["items"]] == ["Second"]
    r = await client.post(f"{API}/notifications/unread", headers=h, json={"ids": [first]})
    assert r.json()["unread"] == 2
    r = await client.post(f"{API}/notifications/read", headers=h, json={})
    assert r.json() == {"changed": 2, "unread": 0}

    # someone else cannot touch my notifications
    assert (await client.delete(f"{API}/notifications/{first}", headers=h_other)).status_code == 404
    assert (await client.get(f"{API}/notifications", headers=h_other)).json()["total"] == 1

    assert (await client.delete(f"{API}/notifications/{first}", headers=h)).status_code == 200
    assert (await client.get(f"{API}/notifications", headers=h)).json()["total"] == 1
    await center.notify(tid, [me], "Third")
    r = await client.post(f"{API}/notifications/dismiss", headers=h, json={"read_only": True})
    assert r.json() == {"changed": 1, "unread": 1}
    assert [i["title"] for i in (await client.get(f"{API}/notifications", headers=h)).json()["items"]] == ["Third"]

    # another tenant sees nothing
    _, h_foreign = await _user(env, uuid.uuid4(), me)
    assert (await client.get(f"{API}/notifications", headers=h_foreign)).json()["total"] == 0


async def test_task_assignment_and_expiry_feed_the_bell(client, env, tenant):
    tid = tenant["tenant_id"]
    assignee, h = await _user(env, tid)
    env.directory.users[assignee] = "it-admins@acme.com"
    notifier = env.app.state.container.task_notifier()
    assert await notifier.handle(tid, {"task_id": str(uuid.uuid4()), "assigned_to": str(assignee),
                                       "title": "Renew SSL", "priority": "high"})
    items = (await client.get(f"{API}/notifications", headers=h)).json()["items"]
    assert items[0]["title"] == "Task assigned: Renew SSL" and items[0]["category"] == "task"
    assert items[0]["severity"] == "warning" and items[0]["link"] == "/modules/tasks"

    env.inventory.items[tid] = [expiring_item(5), expiring_item(20)]
    await env.redis.delete(f"tenant:{tid}:alerts:daily_expiry_sent")
    assert await env.app.state.container.alert_worker().process_tenant(tid)
    items = (await client.get(f"{API}/notifications", headers=h)).json()["items"]
    assert items[0]["category"] == "expiry" and items[0]["severity"] == "critical"
    assert items[0]["title"] == "2 item(s) expire within 30 days"
