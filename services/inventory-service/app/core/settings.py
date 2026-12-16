"""Bootstrap configuration (from environment / .env only).

This service needs no tenant runtime settings; everything else is per-tenant data.
"""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "inventory-service"
    log_level: str = "INFO"
    database_url: str = Field(..., description="postgresql+asyncpg DSN for inventory_db")
    redis_url: str = Field(..., description="Redis DSN")
    jwt_secret: str = Field(..., min_length=32)
    jwt_algorithm: str = "HS256"
    internal_service_token: str = Field(..., min_length=16)
    inventory_encryption_key: str = Field(..., description="Fernet key(s) encrypting license keys at rest")
    otel_exporter_otlp_endpoint: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
