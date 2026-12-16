from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from common_errors import NotFoundError, register_exception_handlers


class Body(BaseModel):
    password: str
    n: int


def test_error_envelope():
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/missing")
    async def missing():
        raise NotFoundError("nope")

    @app.get("/boom")
    async def boom():
        raise RuntimeError("secret internals")

    @app.post("/body")
    async def body(b: Body):
        return b

    c = TestClient(app, raise_server_exceptions=False)
    r = c.get("/missing", headers={"X-Tenant-ID": "t1"})
    assert r.status_code == 404 and r.json()["error_code"] == "NOT_FOUND" and r.json()["tenant_id"] == "t1"
    assert r.json()["timestamp"].endswith("Z")
    r = c.get("/boom")
    assert r.status_code == 500 and "secret" not in r.text
    r = c.post("/body", json={"password": "hunter2", "n": "x"})
    assert r.status_code == 422 and "hunter2" not in r.text
    assert c.get("/nowhere").json()["error_code"] == "NOT_FOUND"
