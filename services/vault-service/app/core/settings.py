"""Bootstrap configuration (environment / .env / K8s secrets only)."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "vault-service"
    log_level: str = "INFO"
    database_url: str = Field(..., description="postgresql+asyncpg DSN for vault_db")
    redis_url: str = Field(..., description="Redis DSN")
    jwt_secret: str = Field(..., min_length=32)
    jwt_algorithm: str = "HS256"
    internal_service_token: str = Field(..., min_length=16)
    identity_service_url: str = Field(..., description="Base URL of the Identity Service (people to share with)")
    # Envelope encryption: "local" uses VAULT_MASTER_KEYS ("kid:fernet_key,..." first = active);
    # "aws-kms" wraps data keys with VAULT_KMS_KEY_ID.
    vault_key_provider: str = "local"
    vault_master_keys: str | None = None
    vault_kms_key_id: str | None = None
    reveal_rate_limit_per_minute: int = 10
    clipboard_ttl_seconds: int = 30
    otel_exporter_otlp_endpoint: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
