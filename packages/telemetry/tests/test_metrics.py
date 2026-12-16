from fastapi import FastAPI
from fastapi.testclient import TestClient

from platform_telemetry import setup_telemetry


def test_metrics_endpoint_counts_requests():
    app = FastAPI()
    setup_telemetry(app, "svc")

    @app.get("/items/{i}")
    async def item(i: int):
        return {"i": i}

    c = TestClient(app)
    c.get("/items/1")
    body = c.get("/metrics").text
    assert 'route="/items/{i}"' in body and "http_requests_total" in body
