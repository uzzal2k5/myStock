import json
import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from platform_logger import CorrelationIdMiddleware, JsonFormatter, correlation_id_var


def test_json_formatter_redacts():
    rec = logging.LogRecord("x", logging.INFO, "f", 1, "hello %s", ("w",), None)
    rec.password = "hunter2"
    rec.path = "/a"
    out = json.loads(JsonFormatter("svc").format(rec))
    assert out["msg"] == "hello w" and out["password"] == "***" and out["path"] == "/a" and out["service"] == "svc"


def test_correlation_id_roundtrip():
    app = FastAPI()
    app.add_middleware(CorrelationIdMiddleware)

    @app.get("/")
    async def root():
        return {"cid": correlation_id_var.get()}

    c = TestClient(app)
    r = c.get("/", headers={"X-Correlation-ID": "abc-123"})
    assert r.headers["x-correlation-id"] == "abc-123" and r.json()["cid"] == "abc-123"
    r = c.get("/", headers={"X-Correlation-ID": "bad value\n"})
    assert r.headers["x-correlation-id"] != "bad value\n"


def test_request_context_records_source():
    from platform_logger import request_context

    app = FastAPI()
    app.add_middleware(CorrelationIdMiddleware)

    @app.get("/")
    async def root():
        return request_context()

    c = TestClient(app)
    body = c.get("/", headers={"X-Forwarded-For": "203.0.113.7, 10.0.0.1", "User-Agent": "Browser/1.0",
                               "X-Correlation-ID": "cid-1"}).json()
    assert body == {"source_ip": "203.0.113.7", "user_agent": "Browser/1.0", "correlation_id": "cid-1"}
    body = c.get("/").json()
    assert body["source_ip"] == "testclient" and body["user_agent"].startswith("testclient")
    assert request_context()["source_ip"] is None
