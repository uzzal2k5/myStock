import json
import os
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet
from tenant_db.testing import create_test_database, drop_test_database

from app.core.dependencies import CSRF_HEADER, CSRF_VALUE
from app.core.settings import Settings
from app.main import create_app
from app.models.components import parse_registry
from app.services.orchestrators.base import UnsupportedActionError

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
API = "/api/v1/myeye"
ADMIN_PASSWORD = "Adm1n-password!"
WEBHOOK_TOKEN = "webhook-token-for-tests"


class FakeOrchestrator:
    name = "fake"
    supported_actions = frozenset({"restart", "redeploy", "scale"})

    def __init__(self):
        self.calls: list[tuple[str, str, Any]] = []
        self.fail = False

    async def status(self, c):
        return {"runtime": "fake", "container": c.runtime.container, "state": "running"}

    async def restart(self, c):
        if self.fail:
            from app.services.orchestrators.base import OrchestratorError
            raise OrchestratorError("engine exploded")
        self.calls.append(("restart", c.name, None))
        return f"restarted {c.name}"

    async def redeploy(self, c):
        raise UnsupportedActionError("no redeploy here")

    async def scale(self, c, replicas):
        self.calls.append(("scale", c.name, replicas))
        return f"scaled {c.name} to {replicas}"


class Upstreams:
    """In-memory Prometheus / Alertmanager / Loki / probed services behind httpx.MockTransport."""

    def __init__(self):
        self.status = {"api-one": 200, "api-two": 200}
        self.es_status = "green"
        self.alerts: list[dict] = []
        self.silences: list[dict] = []
        self.loki_queries: list[str] = []
        self.webhooks: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host in self.status:
            return httpx.Response(self.status[host], json={"status": "ok"})
        if host == "es":
            return httpx.Response(200, json={"status": self.es_status, "number_of_nodes": 1, "unassigned_shards": 0})
        if host == "prometheus":
            q = request.url.params.get("query", "")
            if path.endswith("/query_range"):
                return httpx.Response(200, json={"data": {"result": [{"metric": {}, "values": [[1700000000, "0.5"],
                                                                                              [1700000060, "0.7"]]}]}})
            if "container_cpu" in q:
                return httpx.Response(200, json={"data": {"result": [
                    {"metric": {"name": "mystock_api-one_1"}, "value": [0, "0.25"]},
                    {"metric": {"name": "other"}, "value": [0, "9"]}]}})
            if "up_query" in q:
                return httpx.Response(200, json={"data": {"result": [{"metric": {}, "value": [0, "1"]}]}})
            return httpx.Response(200, json={"data": {"result": []}})
        if host == "alertmanager":
            if path == "/api/v2/alerts":
                return httpx.Response(200, json=self.alerts)
            if path == "/api/v2/silences" and request.method == "GET":
                return httpx.Response(200, json=self.silences)
            if path == "/api/v2/silences":
                body = json.loads(request.content)
                self.silences.append({"id": "s-1", "status": {"state": "active"}, **body})
                return httpx.Response(200, json={"silenceID": "s-1"})
            if path.startswith("/api/v2/silence/"):
                return httpx.Response(200)
        if host == "loki":
            if path.endswith("/query_range"):
                self.loki_queries.append(request.url.params["query"])
                line = json.dumps({"level": "ERROR", "msg": "boom", "correlation_id": "abc-123"})
                return httpx.Response(200, json={"data": {"result": [{
                    "stream": {"service": "api-one", "level": "ERROR"},
                    "values": [["1700000000000000000", line], ["1700000001000000000", "plain text line"]]}]}})
            return httpx.Response(200, json={"data": ["api-one", "api-two"]})
        if host == "hooks.example":
            self.webhooks.append(json.loads(request.content))
            return httpx.Response(200)
        return httpx.Response(404)


REGISTRY = {
    "resource_queries": {
        "match_label": "name",
        "cpu_cores": 'sum by (name) (rate(container_cpu_usage_seconds_total{name=~"{targets}"}[5m]))',
    },
    "components": [
        {"name": "api-one", "display_name": "API One", "kind": "api", "group": "Application", "critical": True,
         "sla_target": 99.9, "depends_on": ["pg"], "probe": {"type": "http", "url": "http://api-one/health"},
         "runtime": {"container": "mystock_api-one_1"}, "metrics_target": "mystock_api-one_1",
         "actions": ["restart", "redeploy", "scale"], "scale": {"min": 1, "max": 4}},
        {"name": "api-two", "display_name": "API Two", "kind": "api", "group": "Application",
         "depends_on": ["api-one"], "probe": {"type": "http", "url": "http://api-two/health"},
         "actions": ["restart"]},
        {"name": "pg", "display_name": "PostgreSQL", "kind": "database", "group": "Data", "critical": True,
         "aliases": ["citus"],
         "probe": {"type": "postgres", "dsn": "${TEST_PG_DSN}"}},
        {"name": "cache", "display_name": "Redis", "kind": "cache", "group": "Data",
         "probe": {"type": "tcp", "address": "127.0.0.1:1", "timeout_seconds": 1}},  # hardcoding: allow
        {"name": "search", "display_name": "Elasticsearch", "kind": "search", "group": "Data",
         "probe": {"type": "elasticsearch", "url": "http://es:9200"}},
        {"name": "nodes", "display_name": "Nodes", "kind": "infrastructure", "group": "Platform",
         "probe": {"type": "prometheus", "query": "up_query"}},
        {"name": "dashboards", "display_name": "Grafana", "kind": "monitoring", "group": "Monitoring"},
    ],
}


@pytest.fixture(scope="session")
async def database():
    db = await create_test_database("myeye", str(MIGRATIONS))
    yield db
    await drop_test_database(db)


@pytest.fixture(scope="session")
async def env(database):
    upstreams = Upstreams()
    http = httpx.AsyncClient(transport=httpx.MockTransport(upstreams.handler))
    registry = parse_registry(REGISTRY, env={"TEST_PG_DSN": database.app_dsn})
    orchestrator = FakeOrchestrator()
    settings = Settings(database_url=database.app_sqlalchemy_url, secret_key="s" * 40,
                        encryption_key=Fernet.generate_key().decode(), webhook_token=WEBHOOK_TOKEN,
                        components_file="unused", run_monitor=False, cookie_secure=False,
                        prometheus_url="http://prometheus:9090", alertmanager_url="http://alertmanager:9093",
                        loki_url="http://loki:3100", grafana_url="https://grafana.example",
                        bootstrap_admin_username="root-admin", bootstrap_admin_password=ADMIN_PASSWORD,
                        action_cooldown_seconds=60, max_failed_logins=3)
    app = create_app(settings, registry=registry, http=http, orchestrator=orchestrator)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://myeye") as client:
            yield type("Env", (), {"client": client, "app": app, "db": database, "up": upstreams,
                                   "orch": orchestrator, "c": app.state.container})
    await http.aclose()


async def login(client: httpx.AsyncClient, username: str, password: str) -> dict[str, str]:
    resp = await client.post(f"{API}/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture(scope="session")
async def admin(env):
    return await login(env.client, "root-admin", ADMIN_PASSWORD)


async def make_operator(env, admin_headers, role: str, username: str | None = None) -> dict[str, str]:
    username = username or f"{role}-{os.urandom(3).hex()}"
    resp = await env.client.post(f"{API}/operators", headers=admin_headers, json={
        "username": username, "display_name": username, "role": role, "password": ADMIN_PASSWORD})
    assert resp.status_code == 201, resp.text
    return await login(env.client, username, ADMIN_PASSWORD)


@pytest.fixture(scope="session")
async def operator(env, admin):
    return await make_operator(env, admin, "operator")


@pytest.fixture(scope="session")
async def viewer(env, admin):
    return await make_operator(env, admin, "viewer")


__all__ = ["API", "CSRF_HEADER", "CSRF_VALUE", "login", "make_operator"]
