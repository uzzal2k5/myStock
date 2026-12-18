from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models.db.tables import downtimes
from tests.conftest import API, WEBHOOK_TOKEN


async def test_probe_cycle_records_state(env, viewer):
    await env.c.monitor.cycle()
    await env.c.monitor.cycle()  # second failure confirms "down" for the unreachable cache
    data = (await env.client.get(f"{API}/overview", headers=viewer)).json()
    by = {i["name"]: i for i in data["components"]}
    assert by["api-one"]["status"] == "up"
    assert by["pg"]["status"] == "up" and "primary" in by["pg"]["detail"]
    assert by["search"]["status"] == "up"
    assert by["nodes"]["status"] == "up"
    assert by["cache"]["status"] == "down"
    assert by["dashboards"]["status"] == "unknown"  # no probe
    assert by["api-one"]["resources"]["cpu_cores"] == 0.25
    assert data["integrations"]["orchestrator"] == "fake"
    assert data["links"]["grafana"] == "https://grafana.example"
    # the unreachable cache opened a probe incident with a downtime record
    incidents = (await env.client.get(f"{API}/incidents", headers=viewer,
                                      params={"component": "cache", "status": "unresolved"})).json()
    assert incidents["total"] == 1 and incidents["items"][0]["source"] == "probe"


async def test_dependency_down_marks_dependents_impacted(env, viewer):
    env.up.status["api-one"] = 503
    await env.c.monitor.cycle()
    await env.c.monitor.cycle()
    by = {i["name"]: i for i in (await env.client.get(f"{API}/overview", headers=viewer)).json()["components"]}
    assert by["api-one"]["status"] == "down"
    assert by["api-two"]["status"] == "impacted" and by["api-two"]["dependencies_down"] == ["api-one"]
    env.up.status["api-one"] = 200
    await env.c.monitor.cycle()
    by = {i["name"]: i for i in (await env.client.get(f"{API}/overview", headers=viewer)).json()["components"]}
    assert by["api-one"]["status"] == "up"
    async with env.c.engine.connect() as conn:
        rows = (await conn.execute(select(downtimes).where(downtimes.c.component == "api-one"))).mappings().all()
    assert rows and all(r["ended_at"] is not None for r in rows)
    resolved = (await env.client.get(f"{API}/incidents", headers=viewer,
                                     params={"component": "api-one", "status": "resolved"})).json()
    assert resolved["total"] >= 1


async def test_elasticsearch_yellow_is_degraded(env, operator):
    env.up.es_status = "yellow"
    resp = await env.client.post(f"{API}/components/search/health-check", headers=operator)
    assert resp.json()["result"]["status"] == "degraded"
    env.up.es_status = "green"


async def test_component_detail_and_history(env, viewer):
    resp = await env.client.get(f"{API}/components/api-one", headers=viewer)
    body = resp.json()
    assert body["runtime_status"]["runtime"] == "fake"
    assert body["dependents"] == ["api-two"]
    assert body["recent_checks"]
    hist = (await env.client.get(f"{API}/components/api-one/history", headers=viewer, params={"window": "1h"})).json()
    assert hist["points"] and hist["points"][-1]["availability"] <= 100
    res = (await env.client.get(f"{API}/components/api-one/resources", headers=viewer)).json()
    assert [p["value"] for p in res["points"]] == [0.5, 0.7]
    assert (await env.client.get(f"{API}/components/nope", headers=viewer)).status_code == 404
    listing = (await env.client.get(f"{API}/components", headers=viewer)).json()["items"]
    assert next(i for i in listing if i["name"] == "api-one")["available_actions"] == ["restart", "redeploy", "scale"]


async def test_run_all_health_checks_is_audited(env, operator, admin):
    resp = await env.client.post(f"{API}/health-check", headers=operator)
    assert resp.json()["results"]["cache"]["status"] == "down"
    audit = (await env.client.get(f"{API}/audit", headers=admin, params={"action": "service.health_check"})).json()
    assert audit["total"] >= 1


async def test_alertmanager_webhook_opens_and_resolves(env, viewer):
    payload = {"alerts": [{"status": "firing", "fingerprint": "fp1", "startsAt": "2026-12-18T00:00:00Z",
                           "labels": {"alertname": "PodCrashLooping", "severity": "critical", "component": "api-two"},
                           "annotations": {"summary": "api-two pods crash looping", "description": "3 restarts"}}]}
    resp = await env.client.post(f"{API}/webhooks/alertmanager", json=payload)
    assert resp.status_code == 401
    auth = {"Authorization": f"Bearer {WEBHOOK_TOKEN}"}
    assert (await env.client.post(f"{API}/webhooks/alertmanager", json=payload, headers=auth)).json() == \
        {"opened": 1, "resolved": 0}
    # duplicate deliveries do not open a second incident
    assert (await env.client.post(f"{API}/webhooks/alertmanager", json=payload, headers=auth)).json()["opened"] == 0
    payload["alerts"][0]["status"] = "resolved"
    assert (await env.client.post(f"{API}/webhooks/alertmanager", json=payload, headers=auth)).json() == \
        {"opened": 0, "resolved": 1}
    items = (await env.client.get(f"{API}/incidents", headers=viewer, params={"component": "api-two"})).json()["items"]
    assert items[0]["status"] == "resolved" and items[0]["severity"] == "critical"

    # A log alert labelled with the compose service name lands on the registered component.
    log_alert = {"alerts": [{"status": "firing", "fingerprint": "fp2",
                             "labels": {"alertname": "ServiceCriticalLogged", "severity": "critical", "service": "citus"},
                             "annotations": {"summary": "citus logged a FATAL error"}}]}
    assert (await env.client.post(f"{API}/webhooks/alertmanager", json=log_alert, headers=auth)).json()["opened"] == 1
    items = (await env.client.get(f"{API}/incidents", headers=viewer, params={"component": "pg"})).json()["items"]
    assert any(i["title"] == "citus logged a FATAL error" for i in items)


async def test_sla_report_and_csv(env, viewer):
    now = datetime.now(timezone.utc)
    params = {"from": (now - timedelta(days=1)).isoformat(), "to": (now + timedelta(minutes=1)).isoformat()}
    report = (await env.client.get(f"{API}/sla", headers=viewer, params=params)).json()
    by = {r["component"]: r for r in report["components"]}
    assert by["pg"]["availability"] == 100.0 and by["pg"]["met"] is True
    assert by["cache"]["availability"] < 100 and by["cache"]["met"] is False
    assert by["dashboards"]["availability"] is None  # never measured
    assert report["summary"]["breached"] >= 1
    csv = await env.client.get(f"{API}/sla", headers=viewer, params=params | {"format": "csv"})
    assert csv.headers["content-type"].startswith("text/csv") and "cache" in csv.text
    downs = (await env.client.get(f"{API}/downtimes", headers=viewer, params={"component": "cache"})).json()
    assert downs["items"][0]["ended_at"] is None
    bad = await env.client.get(f"{API}/sla", headers=viewer, params={"from": params["to"], "to": params["from"]})
    assert bad.status_code == 400


async def test_maintenance_window_suppresses_incident_and_sla(env, operator, viewer):
    now = datetime.now(timezone.utc)
    resp = await env.client.post(f"{API}/maintenance", headers=operator, json={
        "component": "api-two", "starts_at": (now - timedelta(minutes=1)).isoformat(),
        "ends_at": (now + timedelta(hours=1)).isoformat(), "reason": "planned upgrade"})
    assert resp.status_code == 201
    window_id = resp.json()["id"]
    env.up.status["api-two"] = 500
    await env.c.monitor.cycle()
    await env.c.monitor.cycle()
    unresolved = (await env.client.get(f"{API}/incidents", headers=viewer,
                                       params={"component": "api-two", "status": "unresolved"})).json()
    assert unresolved["total"] == 0
    env.up.status["api-two"] = 200
    await env.c.monitor.cycle()
    report = (await env.client.get(f"{API}/sla", headers=viewer, params={"component": "api-two"})).json()
    assert report["components"][0]["downtime_seconds"] == 0
    assert (await env.client.get(f"{API}/maintenance", headers=viewer)).json()["items"]
    assert (await env.client.delete(f"{API}/maintenance/{window_id}", headers=operator)).status_code == 204
    assert (await env.client.delete(f"{API}/maintenance/{window_id}", headers=operator)).status_code == 404


async def test_metrics_exposes_thresholds_and_status(env):
    await env.c.monitor.refresh_gauges()
    text = (await env.client.get("/metrics")).text
    assert 'myeye_threshold{key="host_cpu_percent"} 85.0' in text
    assert 'myeye_component_up{component="cache",kind="cache"} 0.0' in text
    assert "myeye_open_incidents" in text


async def test_purge_and_leader(env):
    assert await env.c.monitor._is_leader() is True
    assert await env.c.monitor._is_leader() is True  # keeps the lock
    await env.c.monitor._release()
    assert await env.c.monitor.purge() >= 0


async def test_health_endpoints_and_console(env):
    assert (await env.client.get("/health/live")).json() == {"status": "ok"}
    assert (await env.client.get("/health/ready")).json() == {"status": "ready"}
    resp = await env.client.get("/")
    assert resp.status_code == 200
    assert "frame-ancestors 'none'" in resp.headers["content-security-policy"]
