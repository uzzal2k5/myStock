from pathlib import Path

import httpx
import pytest
import yaml

from app.models.components import RegistryError, expand_env, load_registry, parse_registry
from app.models.rbac import Perm, permissions_for
from app.models.thresholds import THRESHOLDS
from app.services.logs import build_logql
from app.services.notifications import mask_target, validate_target
from app.services.probes.checkers import _redact, run_probe
from app.services.sla import _merge, _overlap

REPO = Path(__file__).resolve().parents[4]
MYEYE = REPO / "infrastructure" / "myeye"


def _one(**kw):
    return {"components": [{"name": "a", **kw}]}


@pytest.mark.parametrize("data, message", [
    ({}, "at least one"),
    (_one(name="Bad Name"), "invalid component name"),
    (_one(kind="toaster"), "unknown kind"),
    (_one(actions=["nuke"]), "unknown actions"),
    (_one(sla_target=0), "sla_target"),
    (_one(probe={"type": "smoke"}), "unknown probe type"),
    (_one(probe={"type": "http"}), "needs url"),
    (_one(depends_on=["ghost"]), "unknown components"),
    (_one(scale={"min": 3, "max": 1}), "scale.max"),
    (_one(metrics_target="("), "valid regex"),
    ({"components": [{"name": "a"}, {"name": "a"}]}, "unique"),
    ({"components": [{"name": "a", "aliases": ["b"]}, {"name": "b"}]}, "aliases must be unique"),
    ({"resource_queries": {"cpu_cores": "rate(x[5m])"}, "components": [{"name": "a"}]}, "placeholder"),
    ({"resource_queries": {"cpu_cores": "rate(x{n=~'{targets}'}[5m])"}, "components": [{"name": "a"}]}, "sum by"),
])
def test_registry_validation(data, message):
    with pytest.raises(RegistryError, match=message):
        parse_registry(data)


def test_env_expansion_and_public_view_hides_targets():
    reg = parse_registry(_one(probe={"type": "postgres", "dsn": "${PG_DSN}"}, actions=["scale"],
                              scale={"min": 1, "max": 2}), env={"PG_DSN": "postgresql://u:secret@db/x"})
    comp = reg.get("a")
    assert comp.probe.target == "postgresql://u:secret@db/x"
    assert "secret" not in str(comp.public()) and comp.public()["scale"] == {"min": 1, "max": 2}
    assert expand_env(["${MISSING}", 3], env={}) == ["", 3]
    assert reg.dependents_of("a") == [] and reg.get("zzz") is None


def test_resolve_maps_aliases_to_components():
    reg = parse_registry({"components": [{"name": "postgresql", "aliases": ["citus"]}]})
    assert reg.resolve("citus") == "postgresql" and reg.resolve("postgresql") == "postgresql"
    assert reg.resolve("other") == "other" and reg.resolve(None) is None


@pytest.mark.parametrize("name", ["components.yaml", "kubernetes/components.yaml"])
def test_shipped_registries_are_valid(name, monkeypatch):
    reg = load_registry(MYEYE / name)
    names = set(reg.names())
    for required in ("identity-service", "inventory-service", "vault-service", "procurement-service",
                     "operations-service", "communication-service", "system-search-gateway", "web-frontend",
                     "postgresql", "redis", "elasticsearch"):
        assert required in names
    assert reg.resource_queries


def test_threshold_rules_cover_every_threshold():
    rules = yaml.safe_load((MYEYE / "prometheus" / "rules" / "thresholds.rules.yml").read_text())
    recorded = {r["labels"]["key"] for g in rules["groups"] for r in g["rules"]}
    assert recorded == {t.key for t in THRESHOLDS}
    for g in rules["groups"]:
        for r in g["rules"]:
            spec = next(t for t in THRESHOLDS if t.key == r["labels"]["key"])
            assert f"vector({spec.default:g})" in r["expr"]


def test_rbac_hierarchy():
    assert permissions_for("viewer") < permissions_for("operator") < permissions_for("admin")
    assert Perm.ACTION_EXECUTE in permissions_for("operator")
    assert permissions_for("root") == frozenset()


def test_logql_builder():
    q = build_logql(services=[], levels=["warning"], contains=None, correlation_id=None, exclude="health",
                    regex="time.?out")
    assert q == '{service=~".+", level=~"(?i)WARN|WARNING"} != "health" |~ "time.?out"'
    q = build_logql(services=["identity-service", "a.b"], levels=[], contains=None, correlation_id=None)
    assert q == '{service=~"identity-service|a\\\\.b"}'
    for bad in ({"levels": ["LOUD"]}, {"correlation_id": "a b"}, {"regex": "("}):
        args = {"services": [], "levels": [], "contains": None, "correlation_id": None} | bad
        with pytest.raises(Exception):
            build_logql(**args)


def test_notification_target_rules():
    assert mask_target("slack", "https://hooks.slack.example/T/B/secret") == "https://hooks.slack.example/***"
    assert validate_target("email", " a@x.org , b@y.org ") == "a@x.org, b@y.org"
    with pytest.raises(Exception):
        validate_target("email", "not-an-address")
    with pytest.raises(Exception):
        validate_target("teams", "ftp://x")


def test_interval_math():
    from datetime import datetime, timedelta, timezone

    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    merged = _merge([(t, t + timedelta(minutes=10)), (t + timedelta(minutes=5), t + timedelta(minutes=20)),
                     (t + timedelta(hours=1), t + timedelta(hours=2))])
    assert len(merged) == 2 and merged[0][1] == t + timedelta(minutes=20)
    assert _overlap(merged, [(t + timedelta(minutes=15), t + timedelta(hours=1, minutes=30))]) == 300 + 1800


def test_redact_hides_passwords():
    assert "hunter2" not in _redact("could not connect postgresql://u:hunter2@db:5432/x refused")


async def test_probe_types(monkeypatch):
    def handler(request):
        if request.url.host == "slow":
            return httpx.Response(200)
        if request.url.host == "es":
            return httpx.Response(200, json={"status": "red", "number_of_nodes": 1})
        if request.url.host == "es-down":
            return httpx.Response(503)
        return httpx.Response(500)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    reg = parse_registry({"components": [
        {"name": "slow", "probe": {"type": "http", "url": "http://slow/x", "latency_warn_ms": -1}},
        {"name": "err", "probe": {"type": "http", "url": "http://err/x"}},
        {"name": "es", "probe": {"type": "elasticsearch", "url": "http://es"}},
        {"name": "es-down", "probe": {"type": "elasticsearch", "url": "http://es-down"}},
        {"name": "empty", "probe": {"type": "redis", "dsn": "${NOPE}"}},
        {"name": "prom", "probe": {"type": "prometheus", "query": "up"}},
        {"name": "redis", "probe": {"type": "redis", "dsn": "redis://cache:6379/0"}},
        {"name": "none"},
    ]}, env={})

    class Prom:
        def __init__(self, result):
            self.result = result

        async def instant(self, q):
            return self.result

    async def run(name, prom=None):
        return await run_probe(reg.get(name), http=http, prometheus=prom, default_timeout=2)

    assert (await run("slow")).status == "degraded"
    assert (await run("err")).detail == "HTTP 500"
    assert (await run("es")).status == "down"
    assert (await run("es-down")).detail == "HTTP 503"
    assert "empty" in (await run("empty")).detail
    assert (await run("prom")).detail == "Prometheus is not configured"
    assert (await run("prom", Prom([]))).detail == "query returned no data"
    assert (await run("prom", Prom([{"value": [0, "0"]}]))).status == "down"
    assert await run("none") is None

    class FakeRedis:
        async def ping(self):
            return True

        async def info(self, section):
            return {"role": "master"}

        async def aclose(self):
            return None

    from redis.asyncio import Redis

    monkeypatch.setattr(Redis, "from_url", classmethod(lambda cls, *a, **k: FakeRedis()))
    result = await run("redis")
    assert result.status == "up" and "PING ok" in result.detail, result.detail
