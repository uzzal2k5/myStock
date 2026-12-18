import asyncio

from tests.conftest import API


async def test_restart_requires_reason_and_confirmation(env, operator):
    resp = await env.client.post(f"{API}/components/api-one/actions", headers=operator,
                                 json={"action": "restart", "reason": "short", "confirm": True})
    assert resp.status_code == 422
    resp = await env.client.post(f"{API}/components/api-one/actions", headers=operator,
                                 json={"action": "restart", "reason": "pods stuck after deploy", "confirm": False})
    assert resp.status_code == 422


async def test_restart_runs_audits_and_enforces_cooldown(env, operator, admin):
    resp = await env.client.post(f"{API}/components/api-one/actions", headers=operator,
                                 json={"action": "restart", "reason": "pods stuck after deploy", "confirm": True})
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "succeeded"
    assert ("restart", "api-one", None) in env.orch.calls
    again = await env.client.post(f"{API}/components/api-one/actions", headers=operator,
                                  json={"action": "restart", "reason": "pods stuck after deploy", "confirm": True})
    assert again.status_code == 409 and "recently" in again.json()["detail"]
    audit = (await env.client.get(f"{API}/audit", headers=admin, params={"action": "service.restart"})).json()
    outcomes = {i["outcome"] for i in audit["items"]}
    assert {"success", "rejected"} <= outcomes
    history = (await env.client.get(f"{API}/actions", headers=operator, params={"component": "api-one"})).json()
    assert history["items"][0]["status"] == "rejected"


async def test_scale_bounds_and_disallowed_actions(env, operator):
    resp = await env.client.post(f"{API}/components/api-one/actions", headers=operator,
                                 json={"action": "scale", "replicas": 9, "reason": "handle month-end load",
                                       "confirm": True})
    assert resp.status_code == 400
    resp = await env.client.post(f"{API}/components/api-one/actions", headers=operator,
                                 json={"action": "scale", "replicas": 3, "reason": "handle month-end load",
                                       "confirm": True})
    assert resp.status_code == 200 and ("scale", "api-one", 3) in env.orch.calls
    resp = await env.client.post(f"{API}/components/pg/actions", headers=operator,
                                 json={"action": "restart", "reason": "not allowed on the database", "confirm": True})
    assert resp.status_code == 409
    resp = await env.client.post(f"{API}/components/api-one/actions", headers=operator,
                                 json={"action": "redeploy", "reason": "runtime refuses this one", "confirm": True})
    assert resp.status_code == 409  # cooldown from the earlier restart (or runtime refusal)
    resp = await env.client.post(f"{API}/components/ghost/actions", headers=operator,
                                 json={"action": "restart", "reason": "component does not exist", "confirm": True})
    assert resp.status_code == 404


async def test_failed_action_is_recorded_on_open_incident(env, operator):
    created = (await env.client.post(f"{API}/incidents", headers=operator, json={
        "title": "API Two errors", "severity": "warning", "component": "api-two"})).json()
    env.orch.fail = True
    resp = await env.client.post(f"{API}/components/api-two/actions", headers=operator,
                                 json={"action": "restart", "reason": "clear the error state", "confirm": True})
    env.orch.fail = False
    assert resp.status_code == 502
    detail = (await env.client.get(f"{API}/incidents/{created['id']}", headers=operator)).json()
    kinds = [e["kind"] for e in detail["events"]]
    assert kinds == ["opened", "action.restart"] and "failed" in detail["events"][1]["note"]


async def test_incident_lifecycle(env, operator, viewer):
    inc = (await env.client.post(f"{API}/incidents", headers=operator, json={
        "title": "Slow searches", "severity": "info", "component": "search", "summary": "p95 2s"})).json()
    url = f"{API}/incidents/{inc['id']}/events"
    assert (await env.client.post(url, headers=viewer, json={"action": "acknowledge"})).status_code == 403
    assert (await env.client.post(url, headers=operator, json={"action": "acknowledge"})).json()["status"] == \
        "acknowledged"
    assert (await env.client.post(url, headers=operator, json={"action": "acknowledge"})).status_code == 409
    assert (await env.client.post(url, headers=operator, json={"action": "note"})).status_code == 400
    await env.client.post(url, headers=operator, json={"action": "note", "note": "reindexing"})
    done = (await env.client.post(url, headers=operator, json={"action": "resolve", "note": "fixed"})).json()
    assert done["status"] == "resolved" and done["resolved_by"]
    assert (await env.client.post(url, headers=operator, json={"action": "resolve"})).status_code == 409
    reopened = (await env.client.post(url, headers=operator, json={"action": "reopen"})).json()
    assert reopened["status"] == "open"
    assert [e["kind"] for e in reopened["events"]] == ["opened", "acknowledged", "note", "resolved", "reopened"]
    assert (await env.client.post(f"{API}/incidents", headers=operator,
                                  json={"title": "bad", "component": "ghost"})).status_code == 400
    listing = (await env.client.get(f"{API}/incidents", headers=viewer, params={"severity": "info"})).json()
    assert listing["total"] >= 1


async def test_alerts_and_silences(env, operator, viewer, admin):
    env.up.alerts = [
        {"fingerprint": "a", "labels": {"alertname": "HostDiskFull", "severity": "warning"},
         "annotations": {"summary": "disk"}, "status": {"state": "active"}, "startsAt": "2026-12-18T00:00:00Z"},
        {"fingerprint": "b", "labels": {"alertname": "PostgresDown", "severity": "critical", "component": "pg"},
         "annotations": {"summary": "pg down"}, "status": {"state": "active"}, "startsAt": "2026-12-18T00:01:00Z"}]
    alerts = (await env.client.get(f"{API}/alerts", headers=viewer)).json()["items"]
    assert [a["alertname"] for a in alerts] == ["PostgresDown", "HostDiskFull"]
    overview = (await env.client.get(f"{API}/overview", headers=viewer)).json()
    assert overview["firing_alerts"] == 2
    assert (await env.client.post(f"{API}/silences", headers=viewer, json={
        "alertname": "HostDiskFull", "hours": 2, "comment": "known issue"})).status_code == 403
    assert (await env.client.post(f"{API}/silences", headers=operator, json={
        "hours": 2, "comment": "known issue"})).status_code == 400
    resp = await env.client.post(f"{API}/silences", headers=operator, json={
        "alertname": "HostDiskFull", "hours": 2, "comment": "known issue"})
    assert resp.json() == {"silence_id": "s-1"}
    assert (await env.client.get(f"{API}/silences", headers=viewer)).json()["items"][0]["id"] == "s-1"
    assert (await env.client.delete(f"{API}/silences/s-1", headers=operator)).status_code == 204
    assert (await env.client.delete(f"{API}/silences/bad%20id", headers=operator)).status_code == 400
    env.up.alerts = []


async def test_thresholds(env, admin, viewer):
    items = (await env.client.get(f"{API}/thresholds", headers=viewer)).json()["items"]
    assert next(i for i in items if i["key"] == "host_cpu_percent")["value"] == 85
    assert (await env.client.put(f"{API}/thresholds/host_cpu_percent", headers=admin,
                                 json={"value": 150})).status_code == 400
    assert (await env.client.put(f"{API}/thresholds/nope", headers=admin, json={"value": 1})).status_code == 404
    resp = await env.client.put(f"{API}/thresholds/host_cpu_percent", headers=admin, json={"value": 75})
    assert resp.json()["value"] == 75 and resp.json()["updated_by"] == "root-admin"
    assert 'myeye_threshold{key="host_cpu_percent"} 75.0' in (await env.client.get("/metrics")).text
    await env.client.put(f"{API}/thresholds/host_cpu_percent", headers=admin, json={"value": 85})


async def test_log_search_builds_safe_query_and_is_audited(env, operator, admin):
    resp = await env.client.get(f"{API}/logs", headers=operator, params={
        "service": ["api-one"], "level": ["error"], "contains": 'say "hi"', "correlation_id": "abc-123"})
    body = resp.json()
    assert resp.status_code == 200
    assert [ln["message"] for ln in body["lines"]] == [None, "boom"]  # newest first
    assert body["lines"][1]["correlation_id"] == "abc-123" and body["lines"][1]["level"] == "ERROR"
    assert env.up.loki_queries[-1] == \
        '{service=~"api-one", level=~"(?i)ERROR"} |= "abc-123" |= "say \\"hi\\""'
    assert (await env.client.get(f"{API}/logs", headers=operator,
                                 params={"service": ['x"} or {a=~".+']})).status_code == 400
    assert (await env.client.get(f"{API}/logs", headers=operator,
                                 params={"from": "2026-01-01T00:00:00Z", "to": "2026-02-01T00:00:00Z"})).status_code == 400
    assert (await env.client.get(f"{API}/logs/services", headers=operator)).json()["items"] == ["api-one", "api-two"]
    audit = (await env.client.get(f"{API}/audit", headers=admin, params={"action": "log.search"})).json()
    assert audit["total"] >= 1


async def test_notification_channels(env, admin, operator):
    bad = await env.client.post(f"{API}/channels", headers=admin, json={
        "name": "plain", "kind": "webhook", "target": "http://hooks.example/x"})
    assert bad.status_code == 400
    resp = await env.client.post(f"{API}/channels", headers=admin, json={
        "name": "ops-hook", "kind": "webhook", "target": "https://hooks.example/secret-path",
        "min_severity": "warning"})
    assert resp.status_code == 201
    channel = resp.json()
    assert channel["target_masked"] == "https://hooks.example/***"
    assert (await env.client.post(f"{API}/channels", headers=admin, json={
        "name": "ops-hook", "kind": "slack", "target": "https://hooks.example/y"})).status_code == 409
    email = (await env.client.post(f"{API}/channels", headers=admin, json={
        "name": "ops-mail", "kind": "email", "target": "oncall@example.org", "enabled": False})).json()
    assert email["target_masked"] == "on***@example.org"
    assert (await env.client.get(f"{API}/channels", headers=operator)).status_code == 403
    test = (await env.client.post(f"{API}/channels/{channel['id']}/test", headers=admin)).json()
    assert test["results"] == [{"channel": "ops-hook", "ok": True}]
    assert env.up.webhooks[-1]["kind"] == "test"
    # an incident fans out to enabled channels in the background
    await env.client.post(f"{API}/incidents", headers=operator, json={"title": "Hook me", "severity": "critical"})
    await env.c.notifier.drain()
    await asyncio.sleep(0)
    assert any(w.get("title") == "Hook me" for w in env.up.webhooks)
    failing = (await env.client.post(f"{API}/channels/{email['id']}/test", headers=admin)).json()
    assert failing["results"][0]["ok"] is False  # SMTP is not configured in tests
    upd = await env.client.patch(f"{API}/channels/{channel['id']}", headers=admin,
                                 json={"enabled": False, "target": "https://hooks.example/new"})
    assert upd.json()["enabled"] is False
    assert (await env.client.delete(f"{API}/channels/{channel['id']}", headers=admin)).status_code == 204
    assert (await env.client.delete(f"{API}/channels/{channel['id']}", headers=admin)).status_code == 404
    assert len((await env.client.get(f"{API}/channels", headers=admin)).json()["items"]) == 1
