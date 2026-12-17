"""Identity & RBAC Service bootstrap (port 8001)."""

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
from app.services.clients.dns_resolver import DnsTxtResolver
from app.routes.identity_routes import internal_router, router
from app.services.password_hasher import PasswordHasher
from app.services.session_service import SessionService
from app.core.settings import Settings, get_settings
from app.services.clients.ldap_client import LdapDirectoryAuthenticator
from app.services.clients.oidc_client import HttpOidcClient
from app.services.clients.settings_reader import IdentitySettingsReader
from app.services.clients.settings_writer import HttpSettingsWriter
from app.services.messaging.identity_event_publisher import RedisIdentityEventPublisher


def create_app(settings: Settings | None = None, *, redis: Redis | None = None, overrides: dict | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.service_name, settings.log_level)
    overrides = overrides or {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        r = redis or Redis.from_url(settings.redis_url, decode_responses=False)
        db = Database(settings.database_url)
        tokens = TokenService(settings.jwt_secret, settings.jwt_algorithm,
                              access_ttl_seconds=settings.access_token_ttl_seconds)
        config = overrides.get("config") or DynamicConfigManager(
            r, SettingsCipher(settings.settings_encryption_key),
            system_service_url=settings.system_service_url, internal_token=settings.internal_service_token)
        app.state.tenant_auth = TenantAuth(tokens, r, internal_token=settings.internal_service_token,
                                           platform_admin_key=settings.platform_admin_key)
        app.state.container = Container(
            db=db, redis=r, tokens=tokens,
            sessions=SessionService(r, tokens, settings.refresh_token_ttl_seconds),
            hasher=overrides.get("hasher") or PasswordHasher(),
            publisher=RedisIdentityEventPublisher(EventPublisher(r, settings.service_name)),
            directory=overrides.get("directory") or LdapDirectoryAuthenticator(config),
            oidc=overrides.get("oidc") or HttpOidcClient(config),
            settings_reader=IdentitySettingsReader(config),
            settings_writer=overrides.get("settings_writer") or HttpSettingsWriter(
                settings.system_service_url, settings.internal_service_token),
            dns=overrides.get("dns") or DnsTxtResolver(),
        )
        app.state.db, app.state.redis = db, r
        yield
        await db.dispose()
        if redis is None:
            await r.aclose()

    app = FastAPI(title="myStock · Identity & RBAC Service", version="1.0.0", lifespan=lifespan,
                  openapi_url="/api/v1/identity/openapi.json", docs_url="/api/v1/identity/docs")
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
