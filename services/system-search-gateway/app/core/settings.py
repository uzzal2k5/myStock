"""Bootstrap configuration for the System & Search Gateway."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "system-search-gateway"
    log_level: str = "INFO"
    database_url: str = Field(..., description="postgresql+asyncpg DSN for system_db")
    redis_url: str = Field(..., description="Redis DSN")
    jwt_secret: str = Field(..., min_length=32)
    jwt_algorithm: str = "HS256"
    internal_service_token: str = Field(..., min_length=16)
    settings_encryption_key: str = Field(..., description="Fernet key(s) encrypting secret tenant settings")
    elasticsearch_url: str = Field(..., description="Elasticsearch endpoint (bootstrap infrastructure)")
    elasticsearch_api_key: str | None = None
    elasticsearch_index: str = "platform-search"
    otel_exporter_otlp_endpoint: str | None = None
    # Meeting client connection tests (Settings → Meeting clients): public provider endpoints, overridable
    # for sovereign clouds and tests.
    microsoft_login_url: str = "https://login.microsoftonline.com"  # hardcoding: allow (public provider endpoint)
    google_token_url: str = "https://oauth2.googleapis.com/token"  # hardcoding: allow (public provider endpoint)
    zoom_oauth_url: str = "https://zoom.us/oauth/token"  # hardcoding: allow (public provider endpoint)
    slack_api_url: str = "https://slack.com/api"  # hardcoding: allow (public provider endpoint)
    integration_test_timeout_seconds: float = Field(10.0, gt=0, le=60)
    # Only for local development: let CalDAV tests reach servers on private networks.
    integration_allow_private_hosts: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
