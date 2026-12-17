"""System & Search Gateway bootstrap (port 8007). The search indexer runs in ``app/worker.py``."""

from __future__ import annotations

import os

import uuid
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
from app.routes.system_routes import internal_router, router
from app.core.settings import Settings, get_settings
from app.services.clients.elasticsearch_index import ElasticsearchSearchIndex
from app.services.clients.meeting_connectors import MeetingConnectors
from app.core.database import uow_factory
from app.services.messaging.settings_event_publisher import RedisSettingsEvents


def build_search_index(settings: Settings) -> ElasticsearchSearchIndex:  # pragma: no cover - needs ES
    from elasticsearch import AsyncElasticsearch

    client = AsyncElasticsearch(settings.elasticsearch_url, api_key=settings.elasticsearch_api_key)
    return ElasticsearchSearchIndex(client, settings.elasticsearch_index)


def create_app(settings: Settings | None = None, *, redis: Redis | None = None, overrides: dict | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.service_name, settings.log_level)
    overrides = overrides or {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        r = redis or Redis.from_url(settings.redis_url)
        db = Database(settings.database_url)
        cipher = SettingsCipher(settings.settings_encryption_key)
        uow = uow_factory(db)

        async def db_loader(tenant_id: str, category: str) -> dict:
            async with uow(uuid.UUID(tenant_id)) as u:
                items = await u.settings.list(category)
            return {s.config_key: {"value": s.config_value, "is_secret": s.is_secret} for s in items}

        index = overrides.get("index") or build_search_index(settings)
        if hasattr(index, "ensure_index"):
            try:
                await index.ensure_index()
            except Exception:  # pragma: no cover - ES may start after us; indexer retries
                pass
        app.state.tenant_auth = TenantAuth(TokenService(settings.jwt_secret, settings.jwt_algorithm), r,
                                           internal_token=settings.internal_service_token)
        app.state.container = Container(
            db=db, cipher=cipher, config=DynamicConfigManager(r, cipher, loader=db_loader),
            events=RedisSettingsEvents(EventPublisher(r, settings.service_name)), index=index,
            connectors=overrides.get("connectors") or MeetingConnectors(
                {"microsoft_login": settings.microsoft_login_url, "google_token": settings.google_token_url,
                 "zoom_oauth": settings.zoom_oauth_url, "slack_api": settings.slack_api_url},
                settings.integration_test_timeout_seconds,
                allow_private_hosts=settings.integration_allow_private_hosts))
        app.state.db, app.state.redis = db, r
        yield
        await db.dispose()
        if redis is None:
            await r.aclose()

    app = FastAPI(title="myStock · System & Search Gateway", version="1.0.0", lifespan=lifespan,
                  openapi_url="/api/v1/system/openapi.json", docs_url="/api/v1/system/docs")
    app.add_middleware(CorrelationIdMiddleware)
    register_exception_handlers(app)
    setup_telemetry(app, settings.service_name, settings.otel_exporter_otlp_endpoint)
    app.include_router(router)
    app.include_router(internal_router)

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
