"""Service container and the authentication / RBAC dependencies used by every route."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from common_errors import PermissionDeniedError, UnauthorizedError
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.security import TokenService
from app.core.settings import Settings
from app.models.components import Registry
from app.models.rbac import Perm, permissions_for
from app.services.actions import ActionService
from app.services.clients.observability import AlertmanagerClient, LokiClient, PrometheusClient
from app.services.incidents import IncidentService
from app.services.logs import LogService
from app.services.monitor import Monitor
from app.services.notifications import Notifier
from app.services.operators import OperatorService
from app.services.overview import OverviewService
from app.services.settings_store import MaintenanceService, ThresholdService
from app.services.sla import SlaService

SESSION_COOKIE = "myeye_session"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "myeye"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass
class Container:
    settings: Settings
    engine: AsyncEngine
    registry: Registry
    tokens: TokenService
    operators: OperatorService
    incidents: IncidentService
    notifier: Notifier
    monitor: Monitor
    sla: SlaService
    actions: ActionService
    thresholds: ThresholdService
    maintenance: MaintenanceService
    overview: OverviewService
    logs: LogService
    prometheus: PrometheusClient
    alertmanager: AlertmanagerClient
    loki: LokiClient


def container(request: Request) -> Container:
    return request.app.state.container


async def current_operator(request: Request, c: Container = Depends(container)) -> dict[str, Any]:
    """Bearer token (API clients) or the session cookie (console). Re-checks the account on every call,
    so deactivation, role changes and password resets take effect immediately."""
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    via_cookie = False
    if scheme.lower() != "bearer" or not token:
        token = request.cookies.get(SESSION_COOKIE, "")
        via_cookie = True
    if not token:
        raise UnauthorizedError("Sign in required")
    if via_cookie and request.method not in _SAFE_METHODS and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise PermissionDeniedError("Missing CSRF header")
    claims = c.tokens.decode(token.strip())
    op = await c.operators.get(claims.operator_id)
    if op is None or not op["active"] or op["token_version"] != claims.token_version:
        raise UnauthorizedError("Session revoked or expired")
    request.state.operator = op
    return op


def require(perm: Perm) -> Callable[..., Any]:
    async def _dep(op: dict[str, Any] = Depends(current_operator)) -> dict[str, Any]:
        if perm not in permissions_for(op["role"]):
            raise PermissionDeniedError(f"Access denied: requires '{perm.value}' (role {op['role']})")
        return op

    _dep.__rbac__ = perm.value  # route introspection tests check every route is guarded
    return _dep
