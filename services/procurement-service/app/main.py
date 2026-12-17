"""Procurement Service bootstrap (port 8004)."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from common_errors import register_exception_handlers
from dynamic_config import DynamicConfigManager, SettingsCipher
from event_bus import EventPublisher
from fastapi import FastAPI
from platform_logger import CorrelationIdMiddleware, configure_logging
from platform_telemetry import setup_telemetry
from redis.asyncio import Redis
from tenant_auth import TenantAuth, TokenService
from tenant_db import Database

from app.core.dependencies import Container
from app.routes.procurement_routes import router
from app.core.settings import Settings, get_settings
from app.services.clients.identity_client import HttpPeopleDirectory
from app.services.clients.inventory_client import HttpInventoryGateway
from app.services.clients.quote_storage import DynamicPathQuoteStorage
from app.services.messaging.procurement_effects import RedisProcurementEffects


def create_app(settings: Settings | None = None, *, redis: Redis | None = None, overrides: dict | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.service_name, settings.log_level)
    overrides = overrides or {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        r = redis or Redis.from_url(settings.redis_url)
        db = Database(settings.database_url)
        config = overrides.get("config") or DynamicConfigManager(
            r, SettingsCipher(settings.settings_encryption_key),
            system_service_url=settings.system_service_url, internal_token=settings.internal_service_token)
        app.state.tenant_auth = TenantAuth(TokenService(settings.jwt_secret, settings.jwt_algorithm), r,
                                           internal_token=settings.internal_service_token)
        app.state.container = Container(
            db=db,
            inventory=overrides.get("inventory") or HttpInventoryGateway(settings.inventory_service_url,
                                                                         settings.internal_service_token),
            people=overrides.get("people") or HttpPeopleDirectory(settings.identity_service_url,
                                                                  settings.internal_service_token),
            storage=DynamicPathQuoteStorage(config),
            effects=RedisProcurementEffects(r, EventPublisher(r, settings.service_name)),
            max_upload_bytes=settings.max_upload_bytes)
        app.state.db, app.state.redis = db, r
        yield
        await db.dispose()
        if redis is None:
            await r.aclose()

    app = FastAPI(title="myStock · Procurement Service", version="1.0.0", lifespan=lifespan,
                  openapi_url="/api/v1/procurement/openapi.json", docs_url="/api/v1/procurement/docs")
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
    uvicorn.run("app.main:create_app", factory=True, host=os.environ["BIND_HOST"], port=int(os.environ["PORT"]),
                proxy_headers=True)


if __name__ == "__main__":  # pragma: no cover
    run()
