"""Runtime back-ends that inspect and act on workloads (Kubernetes, Podman / Docker, or none)."""

from __future__ import annotations

from typing import Any, Protocol

from common_errors import AppError, ErrorCode

from app.models.components import Component


class OrchestratorError(AppError):
    status_code = 502
    error_code = ErrorCode.UPSTREAM_ERROR


class UnsupportedActionError(AppError):
    status_code = 409
    error_code = ErrorCode.CONFLICT


class Orchestrator(Protocol):
    name: str
    supported_actions: frozenset[str]

    async def status(self, component: Component) -> dict[str, Any]: ...

    async def restart(self, component: Component) -> str: ...

    async def redeploy(self, component: Component) -> str: ...

    async def scale(self, component: Component, replicas: int) -> str: ...


class NoOrchestrator:
    """Monitoring-only mode: no runtime access, every action is refused."""

    name = "none"
    supported_actions: frozenset[str] = frozenset()

    async def status(self, component: Component) -> dict[str, Any]:
        return {"runtime": "none", "detail": "No orchestrator configured (MYEYE_ORCHESTRATOR=none)"}

    async def restart(self, component: Component) -> str:
        raise UnsupportedActionError("Service actions are disabled: no orchestrator is configured")

    redeploy = restart

    async def scale(self, component: Component, replicas: int) -> str:
        raise UnsupportedActionError("Service actions are disabled: no orchestrator is configured")
