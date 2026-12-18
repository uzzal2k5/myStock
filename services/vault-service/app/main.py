"""Credential Vault Service bootstrap (port 8003)."""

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

from app.core.dependencies import Container
from app.routes.vault_routes import router
from app.services.envelope_encryption import AwsKmsKeyProvider, EnvelopeCipher, LocalMasterKeyProvider
from app.core.settings import Settings, get_settings
from app.services.clients.identity_client import HttpPeopleDirectory
from app.services.clients.redis_clients import RedisCredentialCounter, RedisRateLimiter
from app.services.messaging.vault_event_publisher import RedisVaultEventPublisher


def build_key_provider(settings: Settings):
    if settings.vault_key_provider == "aws-kms":  # pragma: no cover
        if not settings.vault_kms_key_id:
            raise ValueError("VAULT_KMS_KEY_ID is required for the aws-kms provider")
        return AwsKmsKeyProvider(settings.vault_kms_key_id)
    return LocalMasterKeyProvider(settings.vault_master_keys or "")


def create_app(settings: Settings | None = None, *, redis: Redis | None = None, people=None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.service_name, settings.log_level)
    cipher = EnvelopeCipher(build_key_provider(settings))  # fail fast on bad key config

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        r = redis or Redis.from_url(settings.redis_url)
        db = Database(settings.database_url)
        app.state.tenant_auth = TenantAuth(TokenService(settings.jwt_secret, settings.jwt_algorithm), r,
                                           internal_token=settings.internal_service_token)
        app.state.container = Container(
            db=db, cipher=cipher, counters=RedisCredentialCounter(r),
            publisher=RedisVaultEventPublisher(EventPublisher(r, settings.service_name)),
            limiter=RedisRateLimiter(r), reveal_limit=settings.reveal_rate_limit_per_minute,
            clipboard_ttl=settings.clipboard_ttl_seconds,
            people=people or HttpPeopleDirectory(settings.identity_service_url, settings.internal_service_token))
        app.state.db, app.state.redis = db, r
        yield
        await db.dispose()
        if redis is None:
            await r.aclose()

    app = FastAPI(title="myStock · Credential Vault Service", version="1.0.0", lifespan=lifespan,
                  openapi_url="/api/v1/vault/openapi.json", docs_url="/api/v1/vault/docs")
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
