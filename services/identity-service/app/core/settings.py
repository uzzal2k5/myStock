"""Bootstrap configuration (from environment / .env only).

Operational settings (LDAP hosts, SSO endpoints, ...) are NOT here: they are tenant settings
resolved at runtime through DynamicConfigManager.
"""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "identity-service"
    log_level: str = "INFO"
    database_url: str = Field(..., description="postgresql+asyncpg DSN for identity_db")
    redis_url: str = Field(..., description="Redis DSN")
    jwt_secret: str = Field(..., min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 3600
    refresh_token_ttl_seconds: int = 7 * 24 * 3600
    internal_service_token: str = Field(..., min_length=16)
    platform_admin_key: str = Field(..., min_length=16)
    settings_encryption_key: str = Field(..., description="Fernet key(s) for secret tenant settings")
    system_service_url: str = Field(..., description="Base URL of the System & Search Gateway")
    otel_exporter_otlp_endpoint: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
