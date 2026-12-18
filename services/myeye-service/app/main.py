"""myEye service bootstrap (port 8008): API, console, probe scheduler and Prometheus metrics."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from common_errors import register_exception_handlers
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from platform_logger import CorrelationIdMiddleware, configure_logging
from platform_telemetry import setup_telemetry
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.dependencies import Container
from app.core.security import TokenService
from app.core.settings import Settings, get_settings
from app.models.components import Registry, load_registry
from app.routes import admin_routes, alert_routes, auth_routes, incident_routes, status_routes
from app.services.actions import ActionService
from app.services.clients.observability import AlertmanagerClient, LokiClient, PrometheusClient
from app.services.incidents import IncidentService
from app.services.logs import LogService
from app.services.monitor import Monitor, MonitorMetrics
from app.services.notifications import Notifier
from app.services.operators import OperatorService
from app.services.orchestrators.base import NoOrchestrator, Orchestrator
from app.services.overview import OverviewService
from app.services.settings_store import MaintenanceService, ThresholdService
from app.services.sla import SlaService

STATIC = Path(__file__).resolve().parent / "static"
_SECURITY_HEADERS = [
    (b"content-security-policy", b"default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
                                 b"connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cache-control", b"no-store"),
]


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def _send(message: Message) -> None:
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).extend(_SECURITY_HEADERS)
            await send(message)

        await self.app(scope, receive, _send)


def build_orchestrator(settings: Settings) -> Orchestrator:
    if settings.orchestrator == "kubernetes":
        from app.services.orchestrators.kubernetes import KubernetesOrchestrator

        return KubernetesOrchestrator(api_url=settings.kubernetes_api_url, token_file=settings.kubernetes_token_file,
                                      ca_file=settings.kubernetes_ca_file)
    if settings.orchestrator == "podman":
        from app.services.orchestrators.podman import PodmanOrchestrator

        return PodmanOrchestrator(settings.container_socket)
    return NoOrchestrator()


def create_app(settings: Settings | None = None, *, registry: Registry | None = None,
               http: httpx.AsyncClient | None = None, orchestrator: Orchestrator | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.service_name, settings.log_level)
    # Every probe is an HTTP call: httpx's per-request INFO lines would drown the real logs.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    app = FastAPI(title="myEye · myStock monitoring", version="1.0.0",
                  openapi_url="/api/v1/myeye/openapi.json", docs_url="/api/v1/myeye/docs", redoc_url=None)
    metrics = setup_telemetry(app, settings.service_name, settings.otel_exporter_otlp_endpoint)
    monitor_metrics = MonitorMetrics(metrics.registry)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        reg = registry or load_registry(settings.components_file)
        client = http or httpx.AsyncClient(timeout=settings.probe_timeout_seconds, follow_redirects=False)
        engine = create_async_engine(settings.database_url, pool_pre_ping=True, pool_size=10, max_overflow=10)
        prometheus = PrometheusClient(settings.prometheus_url, client)
        alertmanager = AlertmanagerClient(settings.alertmanager_url, client)
        loki = LokiClient(settings.loki_url, client, timeout=30)
        notifier = Notifier(engine, settings.encryption_key, client, public_url=settings.public_url, smtp={
            "host": settings.smtp_host, "port": settings.smtp_port, "username": settings.smtp_username,
            "password": settings.smtp_password, "from": settings.smtp_from, "starttls": settings.smtp_starttls})
        monitor = Monitor(engine, settings.database_url, reg, client, prometheus if prometheus.configured else None,
                          notifier, monitor_metrics, interval=settings.probe_interval_seconds,
                          timeout=settings.probe_timeout_seconds, retention_days=settings.check_retention_days)
        operators = OperatorService(engine, max_failed=settings.max_failed_logins,
                                    lockout_minutes=settings.lockout_minutes)
        orch = orchestrator or build_orchestrator(settings)
        app.state.container = Container(
            settings=settings, engine=engine, registry=reg,
            tokens=TokenService(settings.secret_key, settings.session_minutes), operators=operators,
            incidents=IncidentService(engine, notifier, reg), notifier=notifier, monitor=monitor,
            sla=SlaService(engine, reg),
            actions=ActionService(engine, reg, orch, settings.action_cooldown_seconds),
            thresholds=ThresholdService(engine), maintenance=MaintenanceService(engine, reg),
            overview=OverviewService(engine, reg, prometheus, alertmanager), logs=LogService(loki),
            prometheus=prometheus, alertmanager=alertmanager, loki=loki)
        await operators.bootstrap(settings.bootstrap_admin_username, settings.bootstrap_admin_password)
        task = asyncio.create_task(monitor.run_forever()) if settings.run_monitor else None
        yield
        await monitor.stop()
        if task:
            await task
        await notifier.drain()
        if http is None:
            await client.aclose()
        await engine.dispose()

    app.router.lifespan_context = lifespan
    app.add_middleware(CorrelationIdMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    register_exception_handlers(app)
    for module in (auth_routes, status_routes, incident_routes, alert_routes, admin_routes):
        app.include_router(module.router)

    @app.get("/health/live", include_in_schema=False)
    async def live() -> dict:
        return {"status": "ok"}

    @app.get("/health/ready", include_in_schema=False)
    async def ready() -> dict:
        async with app.state.container.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ready"}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    async def console() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    return app


def run() -> None:  # pragma: no cover
    import uvicorn

    uvicorn.run("app.main:create_app", factory=True, host=os.environ["BIND_HOST"], port=int(os.environ["PORT"]),
                proxy_headers=True)


if __name__ == "__main__":  # pragma: no cover
    run()
