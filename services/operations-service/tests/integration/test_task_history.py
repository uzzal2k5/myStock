import uuid

from ..conftest import API, headers_with


async def test_status_changes_and_comments_are_kept_in_history(client, env, tenant):
    h = {**tenant["headers"], "X-Forwarded-For": "198.51.100.20", "User-Agent": "Browser/2.0"}
    task = (await client.post(f"{API}/tasks", headers=h, json={"title": "Patch the VPN gateway"})).json()
    tid = task["task_id"]

    moved = await client.patch(f"{API}/tasks/{tid}", headers=h,
                               json={"status": "in_progress", "comment": "Started: maintenance window booked"})
    assert moved.status_code == 200 and moved.json()["status"] == "in_progress"
    assert "comment" not in moved.json()
    note = await client.patch(f"{API}/tasks/{tid}", headers=h, json={"comment": "  Vendor patch downloaded  "})
    assert note.status_code == 200
    await client.patch(f"{API}/tasks/{tid}", headers=h, json={"priority": "high"})
    empty = await client.patch(f"{API}/tasks/{tid}", headers=h, json={})
    assert empty.status_code == 400
    too_long = await client.patch(f"{API}/tasks/{tid}", headers=h, json={"comment": "x" * 4001})
    assert too_long.status_code == 422

    history = (await client.get(f"{API}/tasks/{tid}/history", headers=h)).json()["items"]
    assert [e["action"] for e in history] == ["updated", "commented", "status_changed", "created"]
    assert history[0]["changes"] == {"priority": {"from": "medium", "to": "high"}}
    assert history[1]["comment"] == "Vendor patch downloaded" and history[1]["changes"] == {}
    status = history[2]
    assert (status["from_status"], status["to_status"]) == ("open", "in_progress")
    assert status["comment"] == "Started: maintenance window booked"
    assert status["actor_email"] == "tester@example.com"
    assert history[3]["to_status"] == "open" and history[3]["changes"]["title"]["to"] == "Patch the VPN gateway"
    assert (await client.get(f"{API}/tasks/{uuid.uuid4()}/history", headers=h)).status_code == 404

    audit = (await client.get(f"{API}/audit?limit=10", headers=h)).json()
    assert audit["total"] == 4
    first = audit["items"][-1]
    assert first["action"] == "task.created" and first["source_ip"] == "198.51.100.20"
    assert first["user_agent"] == "Browser/2.0" and first["target_type"] == "task"
    assert audit["items"][-2]["details"]["comment"] == "Started: maintenance window booked"


async def test_history_and_audit_access(client, env, tenant):
    task = (await client.post(f"{API}/tasks", headers=tenant["headers"], json={"title": "x"})).json()
    reader = await headers_with(env, tenant["tenant_id"], ["tasks:read"])
    assert (await client.get(f"{API}/tasks/{task['task_id']}/history", headers=reader)).status_code == 200
    assert (await client.patch(f"{API}/tasks/{task['task_id']}", headers=reader,
                               json={"comment": "hi"})).status_code == 403
    assert (await client.get(f"{API}/audit", headers=reader)).status_code == 403
    other = await headers_with(env, uuid.uuid4(), None)
    assert (await client.get(f"{API}/tasks/{task['task_id']}/history", headers=other)).status_code == 404


async def test_meeting_platform_and_join_link(client, tenant):
    h = tenant["headers"]
    body = {"title": "Quarterly review", "scheduled_at": "2027-01-10T09:00:00Z", "platform": "teams",
            "join_url": "https://teams.example.com/l/meetup-join/abc"}
    created = await client.post(f"{API}/meetings", headers=h, json=body)
    assert created.status_code == 201 and created.json()["platform"] == "teams"
    assert created.json()["join_url"] == body["join_url"]
    bad = await client.post(f"{API}/meetings", headers=h, json={**body, "join_url": "javascript:alert(1)"})
    assert bad.status_code == 422
    assert (await client.post(f"{API}/meetings", headers=h, json={**body, "platform": "skype"})).status_code == 422
    mid = created.json()["meeting_id"]
    moved = await client.patch(f"{API}/meetings/{mid}", headers=h, json={"platform": "zoom", "join_url": None})
    assert moved.json()["platform"] == "zoom" and moved.json()["join_url"] is None
