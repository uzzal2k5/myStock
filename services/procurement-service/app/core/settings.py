"""Bootstrap configuration. The quote storage directory is a tenant setting
(``storage_paths.procurement_quotes_dir``) resolved at runtime, never configured here."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "procurement-service"
    log_level: str = "INFO"
    database_url: str = Field(..., description="postgresql+asyncpg DSN for procurement_db")
    redis_url: str = Field(..., description="Redis DSN")
    jwt_secret: str = Field(..., min_length=32)
    jwt_algorithm: str = "HS256"
    internal_service_token: str = Field(..., min_length=16)
    settings_encryption_key: str = Field(..., description="Fernet key(s) for secret tenant settings")
    system_service_url: str = Field(..., description="Base URL of the System & Search Gateway")
    inventory_service_url: str = Field(..., description="Base URL of the Core Inventory Service")
    identity_service_url: str = Field(..., description="Base URL of the Identity Service (user directory)")
    max_upload_bytes: int = 20 * 1024 * 1024
    otel_exporter_otlp_endpoint: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
