"""Podman back-end over the Docker-compatible REST API socket (works with Docker too).

Mount the engine socket into the myEye container and set MYEYE_CONTAINER_SOCKET. Prefer the rootless
user socket: whoever can call it controls every container of that user.

* restart   restarts the container (``podman restart``)
* redeploy  not available for single-host compose stacks (rebuild + ``make up``); refused
* scale     not available for compose stacks; refused
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from app.models.components import Component
from app.services.orchestrators.base import OrchestratorError, UnsupportedActionError


class PodmanOrchestrator:
    name = "podman"
    supported_actions = frozenset({"restart"})

    def __init__(self, socket_path: str | None, client: httpx.AsyncClient | None = None):
        if client is None and not socket_path:
            raise ValueError("MYEYE_CONTAINER_SOCKET is required for MYEYE_ORCHESTRATOR=podman")
        self.client = client or httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=socket_path),
                                                  base_url="http://engine", timeout=60)  # hardcoding: allow - unix socket

    @staticmethod
    def _name(c: Component) -> str:
        if not c.runtime.container:
            raise UnsupportedActionError(f"{c.name} has no container configured")
        return quote(c.runtime.container, safe="")

    async def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            resp = await self.client.request(method, path, **kwargs)
        except (httpx.HTTPError, OSError) as exc:
            raise OrchestratorError(f"Container engine unreachable: {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            msg = resp.json().get("message", "") if resp.content else resp.reason_phrase
            raise OrchestratorError(f"Container engine HTTP {resp.status_code}: {msg}")
        return resp

    async def status(self, c: Component) -> dict[str, Any]:
        info = (await self._call("GET", f"/containers/{self._name(c)}/json")).json()
        state = info.get("State", {})
        health = state.get("Health") or {}
        return {"runtime": "podman", "container": c.runtime.container, "state": state.get("Status"),
                "running": state.get("Running"), "health": health.get("Status"),
                "restarts": info.get("RestartCount", 0), "started_at": state.get("StartedAt"),
                "exit_code": state.get("ExitCode"), "oom_killed": state.get("OOMKilled"),
                "image": info.get("Config", {}).get("Image")}

    async def restart(self, c: Component) -> str:
        await self._call("POST", f"/containers/{self._name(c)}/restart", params={"t": 20})
        return f"Restarted container {c.runtime.container}"

    async def redeploy(self, c: Component) -> str:
        raise UnsupportedActionError("Redeploy is not available for Podman compose stacks: rebuild and run 'make up'")

    async def scale(self, c: Component, replicas: int) -> str:
        raise UnsupportedActionError("Scaling is not available for Podman compose stacks")
