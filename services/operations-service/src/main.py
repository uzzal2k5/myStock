"""Operations Service bootstrap (port 8005)."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from common_errors import register_exception_handlers
from event_bus import EventPublisher
from fastapi import FastAPI
from platform_logger import CorrelationIdMiddleware, configure_logging
from platform_telemetry import setup_telemetry
from redis.asyncio import Redis
from tenant_auth import TenantAuth, TokenService
from tenant_db import Database

from .api.rest.middlewares.dependencies import Container
from .api.rest.routes.operations_routes import router
from .config.settings import Settings, get_settings
from .infrastructure.clients.redis_counters import RedisOperationsCounters
from .infrastructure.messaging.task_notifier import EventBusTaskNotifier


def create_app(settings: Settings | None = None, *, redis: Redis | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.service_name, settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        r = redis or Redis.from_url(settings.redis_url)
        db = Database(settings.database_url)
        app.state.tenant_auth = TenantAuth(TokenService(settings.jwt_secret, settings.jwt_algorithm), r,
                                           internal_token=settings.internal_service_token)
        app.state.container = Container(
            db=db, notifier=EventBusTaskNotifier(EventPublisher(r, settings.service_name)),
            counters=RedisOperationsCounters(r), window_days=settings.upcoming_meeting_window_days)
        app.state.db, app.state.redis = db, r
        yield
        await db.dispose()
        if redis is None:
            await r.aclose()

    app = FastAPI(title="Operations Service", version="1.0.0", lifespan=lifespan,
                  openapi_url="/api/v1/operations/openapi.json", docs_url="/api/v1/operations/docs")
    app.add_middleware(CorrelationIdMiddleware)
    register_exception_handlers(app)
    setup_telemetry(app, settings.service_name, settings.otel_exporter_otlp_endpoint)
    app.include_router(router)

    @app.get("/health/live", include_in_schema=False)
    async def live() -> dict:
        return {"status": "ok"}

    @app.get("/health/ready", include_in_schema=False)
    async def ready() -> dict:
        await app.state.db.ping()
        await app.state.redis.ping()
        return {"status": "ready"}

    return app


def run() -> None:  # pragma: no cover
    import uvicorn

    # Local runs only; containers start uvicorn from the Dockerfile. Values come from .env.
    uvicorn.run("src.main:create_app", factory=True, host=os.environ["BIND_HOST"], port=int(os.environ["PORT"]),
                proxy_headers=True)


if __name__ == "__main__":  # pragma: no cover
    run()
