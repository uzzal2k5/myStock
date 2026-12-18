import json

import httpx
import pytest

from app.models.components import parse_registry
from app.services.orchestrators.base import NoOrchestrator, OrchestratorError, UnsupportedActionError
from app.services.orchestrators.kubernetes import KubernetesOrchestrator
from app.services.orchestrators.podman import PodmanOrchestrator

REG = parse_registry({"components": [
    {"name": "web", "kind": "frontend", "probe": {"type": "none"},
     "runtime": {"namespace": "mystock", "deployment": "web-frontend", "container": "mystock_web-frontend_1"},
     "actions": ["restart", "redeploy", "scale"], "scale": {"min": 1, "max": 3}},
    {"name": "bare", "kind": "api", "runtime": {}},
    {"name": "sts", "kind": "database", "runtime": {"namespace": "mystock", "deployment": "pg", "kind": "CronJob"}},
]})
WEB, BARE, STS = REG.get("web"), REG.get("bare"), REG.get("sts")


def _pod(name, ready, reason=None, restarts=0, oom=False):
    cs = {"ready": ready, "restartCount": restarts, "state": {}, "lastState": {}}
    if reason:
        cs["state"] = {"waiting": {"reason": reason}}
    if oom:
        cs["lastState"] = {"terminated": {"reason": "OOMKilled"}}
    return {"metadata": {"name": name}, "spec": {"nodeName": "n1"},
            "status": {"phase": "Running", "containerStatuses": [cs], "startTime": "2026-12-18T00:00:00Z"}}


class FakeKube:
    def __init__(self):
        self.requests: list[tuple[str, str, dict | None]] = []
        self.pods = [_pod("web-a", True), _pod("web-b", False, "CrashLoopBackOff", 7), _pod("web-c", True, oom=True)]

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, request.url.path, body))
        assert request.headers["authorization"] == "Bearer sa-token"
        path = request.url.path
        if path.endswith("/deployments/web-frontend") and request.method == "GET":
            return httpx.Response(200, json={
                "metadata": {"name": "web-frontend", "generation": 4},
                "spec": {"replicas": 3, "selector": {"matchLabels": {"app.kubernetes.io/name": "web-frontend"}},
                         "template": {"spec": {"containers": [{"image": "web:1"}]}}},
                "status": {"readyReplicas": 2, "availableReplicas": 2, "updatedReplicas": 3, "observedGeneration": 4}})
        if path.endswith("/pods") and request.method == "GET":
            assert request.url.params["labelSelector"] == "app.kubernetes.io/name=web-frontend"
            return httpx.Response(200, json={"items": self.pods})
        if request.method in ("DELETE", "PATCH"):
            assert request.method != "PATCH" or \
                request.headers["content-type"] == "application/strategic-merge-patch+json"
            return httpx.Response(200, json={})
        return httpx.Response(404, json={"message": "not found"})


@pytest.fixture
def kube(tmp_path):
    token = tmp_path / "token"
    token.write_text("sa-token\n")
    fake = FakeKube()
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    orch = KubernetesOrchestrator(client, api_url="https://kube.example", token_file=str(token),
                                  ca_file=str(tmp_path / "missing-ca"))
    return orch, fake


async def test_kubernetes_status_summarises_pods(kube):
    orch, _ = kube
    st = await orch.status(WEB)
    assert st["desired"] == 3 and st["ready"] == 2 and st["images"] == ["web:1"]
    by = {p["name"]: p for p in st["pods"]}
    assert by["web-b"]["reasons"] == ["CrashLoopBackOff"] and by["web-b"]["restarts"] == 7
    assert by["web-c"]["reasons"] == ["OOMKilled (last)"]


async def test_kubernetes_restart_deletes_only_not_ready_pods(kube):
    orch, fake = kube
    msg = await orch.restart(WEB)
    assert msg.endswith("web-b")
    deletes = [r for r in fake.requests if r[0] == "DELETE"]
    assert [d[1] for d in deletes] == ["/api/v1/namespaces/mystock/pods/web-b"]
    fake.pods = [_pod("web-a", True)]
    assert "nothing restarted" in await orch.restart(WEB)


async def test_kubernetes_redeploy_and_scale_patch(kube):
    orch, fake = kube
    await orch.redeploy(WEB)
    method, path, body = fake.requests[-1]
    assert method == "PATCH" and path == "/apis/apps/v1/namespaces/mystock/deployments/web-frontend"
    assert "kubectl.kubernetes.io/restartedAt" in body["spec"]["template"]["metadata"]["annotations"]
    await orch.scale(WEB, 2)
    assert fake.requests[-1] == ("PATCH", "/apis/apps/v1/namespaces/mystock/deployments/web-frontend/scale",
                                 {"spec": {"replicas": 2}})


async def test_kubernetes_errors(kube, tmp_path):
    orch, _ = kube
    with pytest.raises(UnsupportedActionError):
        await orch.status(BARE)
    with pytest.raises(UnsupportedActionError):
        await orch.redeploy(STS)
    missing = parse_registry({"components": [{"name": "x", "runtime": {"namespace": "mystock",
                                                                        "deployment": "nope"}}]}).get("x")
    with pytest.raises(OrchestratorError, match="HTTP 404"):
        await orch.status(missing)
    outside = KubernetesOrchestrator(httpx.AsyncClient(), api_url="", token_file=str(tmp_path / "t"))
    outside.api_url = ""
    with pytest.raises(OrchestratorError, match="not running in a cluster"):
        await outside.status(WEB)
    with pytest.raises(OrchestratorError, match="not running in a cluster"):
        await outside.scale(WEB, 1)


async def test_kubernetes_patch_error_and_transport_error(tmp_path):
    token = tmp_path / "token"
    token.write_text("sa-token")

    def boom(request):
        if request.method == "PATCH":
            return httpx.Response(403, text="forbidden")
        raise httpx.ConnectError("down")

    orch = KubernetesOrchestrator(httpx.AsyncClient(transport=httpx.MockTransport(boom)),
                                  api_url="https://kube.example", token_file=str(token))
    with pytest.raises(OrchestratorError, match="HTTP 403"):
        await orch.scale(WEB, 2)
    with pytest.raises(OrchestratorError, match="ConnectError"):
        await orch.status(WEB)


async def test_podman_status_and_restart():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, dict(request.url.params)))
        if request.url.path == "/containers/mystock_web-frontend_1/json":
            return httpx.Response(200, json={"State": {"Status": "running", "Running": True,
                                                       "Health": {"Status": "healthy"}, "OOMKilled": False},
                                             "RestartCount": 2, "Config": {"Image": "localhost/web"}})
        if request.url.path.endswith("/restart"):
            return httpx.Response(204)
        return httpx.Response(404, json={"message": "no such container"})

    orch = PodmanOrchestrator(None, httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://e"))
    st = await orch.status(WEB)
    assert st["health"] == "healthy" and st["restarts"] == 2
    assert await orch.restart(WEB) == "Restarted container mystock_web-frontend_1"
    assert seen[-1] == ("POST", "/containers/mystock_web-frontend_1/restart", {"t": "20"})
    with pytest.raises(UnsupportedActionError):
        await orch.redeploy(WEB)
    with pytest.raises(UnsupportedActionError):
        await orch.scale(WEB, 2)
    with pytest.raises(UnsupportedActionError):
        await orch.status(BARE)
    ghost = parse_registry({"components": [{"name": "g", "runtime": {"container": "ghost"}}]}).get("g")
    with pytest.raises(OrchestratorError, match="no such container"):
        await orch.status(ghost)


async def test_podman_unreachable_and_config():
    def down(request):
        raise httpx.ConnectError("refused")

    orch = PodmanOrchestrator(None, httpx.AsyncClient(transport=httpx.MockTransport(down), base_url="http://e"))
    with pytest.raises(OrchestratorError, match="unreachable"):
        await orch.restart(WEB)
    with pytest.raises(ValueError):
        PodmanOrchestrator(None)
    assert PodmanOrchestrator("/tmp/sock").supported_actions == {"restart"}


async def test_no_orchestrator_refuses_everything():
    orch = NoOrchestrator()
    assert (await orch.status(WEB))["runtime"] == "none"
    for call in (orch.restart(WEB), orch.redeploy(WEB), orch.scale(WEB, 1)):
        with pytest.raises(UnsupportedActionError):
            await call
