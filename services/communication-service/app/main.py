"""Communication Service bootstrap (port 8006). The async worker lives in ``app/worker.py``."""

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
from app.routes.communication_routes import router
from app.core.settings import Settings, get_settings
from app.services.clients.attachment_storage import DynamicPathAttachmentStorage
from app.services.clients.mail_clients import ImapReader, SmtpTransport
from app.services.clients.service_clients import IdentityDirectoryClient, InventoryExpiryClient
from app.services.messaging.email_index_publisher import EmailIndexPublisher


def build_container(settings: Settings, redis: Redis, db: Database, overrides: dict | None = None) -> Container:
    o = overrides or {}
    config = o.get("config") or DynamicConfigManager(
        redis, SettingsCipher(settings.settings_encryption_key),
        system_service_url=settings.system_service_url, internal_token=settings.internal_service_token)
    return Container(
        db=db, redis=redis,
        transport=o.get("transport") or SmtpTransport(config),
        reader=o.get("reader") or ImapReader(config),
        storage=DynamicPathAttachmentStorage(config),
        directory=o.get("directory") or IdentityDirectoryClient(settings.identity_service_url,
                                                                settings.internal_service_token),
        inventory=o.get("inventory") or InventoryExpiryClient(settings.inventory_service_url,
                                                              settings.internal_service_token),
        settings=config,
        indexer=EmailIndexPublisher(EventPublisher(redis, settings.service_name)),
        max_attachment_bytes=settings.max_attachment_bytes, max_attachments=settings.max_attachments,
        imap_fetch_limit=settings.imap_fetch_limit, dedup_seconds=settings.alert_dedup_seconds,
        inquiry_email=str(settings.pipaops_inquiry_email) if settings.pipaops_inquiry_email else None,
        inquiry_hourly_limit=settings.inquiry_hourly_limit,
    )


def create_app(settings: Settings | None = None, *, redis: Redis | None = None, overrides: dict | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.service_name, settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        r = redis or Redis.from_url(settings.redis_url)
        db = Database(settings.database_url)
        app.state.tenant_auth = TenantAuth(TokenService(settings.jwt_secret, settings.jwt_algorithm), r,
                                           internal_token=settings.internal_service_token)
        app.state.container = build_container(settings, r, db, overrides)
        app.state.db, app.state.redis = db, r
        yield
        await db.dispose()
        if redis is None:
            await r.aclose()

    app = FastAPI(title="myStock · Communication Service", version="1.0.0", lifespan=lifespan,
                  openapi_url="/api/v1/communications/openapi.json", docs_url="/api/v1/communications/docs")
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
