"""Bootstrap configuration. SMTP/IMAP servers, alert thresholds and the attachment directory are
tenant settings (categories ``smtp``, ``imap``, ``alerts``, ``storage_paths``) resolved at runtime."""

from functools import lru_cache

from pydantic import EmailStr, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "communication-service"
    log_level: str = "INFO"
    database_url: str = Field(..., description="postgresql+asyncpg DSN for communication_db")
    redis_url: str = Field(..., description="Redis DSN")
    jwt_secret: str = Field(..., min_length=32)
    jwt_algorithm: str = "HS256"
    internal_service_token: str = Field(..., min_length=16)
    settings_encryption_key: str = Field(..., description="Fernet key(s) for secret tenant settings")
    system_service_url: str = Field(..., description="System & Search Gateway base URL")
    identity_service_url: str = Field(..., description="Identity Service base URL")
    inventory_service_url: str = Field(..., description="Core Inventory Service base URL")
    max_attachment_bytes: int = 25 * 1024 * 1024
    max_attachments: int = 10
    alert_interval_seconds: int = 3600
    alert_dedup_seconds: int = 86400
    imap_fetch_limit: int = 50
    otel_exporter_otlp_endpoint: str | None = None
    # PipaOps Contact page: inquiries are always stored; they are also mailed here when it is set.
    pipaops_inquiry_email: EmailStr | None = None
    inquiry_hourly_limit: int = Field(5, ge=1, le=100)

    @field_validator("pipaops_inquiry_email", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
