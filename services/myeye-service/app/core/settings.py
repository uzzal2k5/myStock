"""Bootstrap configuration (environment / .env / Kubernetes secrets only)."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="MYEYE_", extra="ignore")

    service_name: str = "myeye-service"
    log_level: str = "INFO"
    # myEye keeps its own database so monitoring keeps working while the myStock databases are down.
    database_url: str = Field(..., description="postgresql+asyncpg DSN for myeye_db")
    secret_key: str = Field(..., min_length=32, description="Signs operator session tokens")
    encryption_key: str = Field(..., description="Fernet key for notification channel targets")
    webhook_token: str = Field(..., min_length=16, description="Bearer token Alertmanager sends to the webhook")
    session_minutes: int = 480
    cookie_secure: bool = True
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    # First start only: creates this admin when no operator exists yet (then remove from the env).
    bootstrap_admin_username: str | None = None
    bootstrap_admin_password: str | None = None

    components_file: str = Field(..., description="Path of the component registry (components.yaml)")
    probe_interval_seconds: float = 15.0
    probe_timeout_seconds: float = 5.0
    check_retention_days: int = 35
    run_monitor: bool = True

    prometheus_url: str | None = None
    alertmanager_url: str | None = None
    loki_url: str | None = None
    grafana_url: str | None = None  # browser-facing link only

    orchestrator: Literal["none", "kubernetes", "podman"] = "none"
    container_socket: str | None = None  # podman/docker API socket for orchestrator=podman
    kubernetes_api_url: str | None = None  # defaults to the in-cluster service account
    kubernetes_token_file: str | None = None
    kubernetes_ca_file: str | None = None
    action_cooldown_seconds: int = 120

    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    smtp_starttls: bool = True
    public_url: str | None = None  # used in notification links

    otel_exporter_otlp_endpoint: str | None = None

    @field_validator("database_url")
    @classmethod
    def _asyncpg_driver(cls, v: str) -> str:
        """Accepts plain postgresql:// URLs (e.g. a CloudNativePG app secret) and selects asyncpg."""
        for prefix in ("postgresql://", "postgres://"):
            if v.startswith(prefix):
                return "postgresql+asyncpg://" + v[len(prefix):]
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
