"""DynamicConfigManager: zero-hardcoding runtime configuration.

Operational paths, URLs, SMTP/IMAP hosts and AD/LDAP/SSO parameters are tenant settings owned by
the System & Search Gateway (``tenant_settings`` table). Other services never read that table
directly (database-per-service); they resolve settings through this manager:

1. ``GET tenant:{tid}:settings:{category}`` from Redis (300 s TTL).
2. On a miss, call the System service internal API and cache the result.

Secret settings stay Fernet ciphertext in transit and in Redis; they are decrypted in-process only
when read, using the bootstrap ``SETTINGS_ENCRYPTION_KEY``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
from common_errors import ConfigurationMissingError, UpstreamServiceError
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from redis.asyncio import Redis

DEFAULT_TTL_SECONDS = 300

# Raw category payload: {config_key: {"value": str, "is_secret": bool}}
RawCategory = dict[str, dict[str, Any]]
Loader = Callable[[str, str], Awaitable[RawCategory]]


def settings_cache_key(tenant_id: Any, category: str) -> str:
    return f"tenant:{tenant_id}:settings:{category}"


def user_smtp_category(user_id: Any) -> str:
    """Settings category of one user's personal SMTP override (see the System gateway)."""
    return f"user_smtp.{user_id}"


class SettingsCipher:
    """Fernet envelope for secret settings. Accepts comma-separated keys (first = active) for rotation."""

    def __init__(self, keys: str):
        parts = [k.strip() for k in (keys or "").split(",") if k.strip()]
        if not parts:
            raise ValueError("SETTINGS_ENCRYPTION_KEY is required")
        self._fernet = MultiFernet([Fernet(k.encode()) for k in parts])

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode()).decode()
        except InvalidToken as exc:
            raise ConfigurationMissingError("Stored secret setting cannot be decrypted") from exc


class DynamicConfigManager:
    def __init__(
        self,
        redis: Redis,
        cipher: SettingsCipher,
        *,
        system_service_url: str | None = None,
        internal_token: str | None = None,
        loader: Loader | None = None,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        http_client: httpx.AsyncClient | None = None,
    ):
        if loader is None and not system_service_url:
            raise ValueError("Either a loader or SYSTEM_SERVICE_URL must be provided")
        self.redis = redis
        self.cipher = cipher
        self.system_service_url = (system_service_url or "").rstrip("/")
        self.internal_token = internal_token or ""
        self.loader = loader or self._http_loader
        self.ttl = ttl_seconds
        self._http = http_client

    async def _http_loader(self, tenant_id: str, category: str) -> RawCategory:
        client = self._http or httpx.AsyncClient(timeout=5.0)
        try:
            resp = await client.get(
                f"{self.system_service_url}/internal/v1/settings/{category}",
                headers={"X-Internal-Token": self.internal_token, "X-Tenant-ID": tenant_id},
            )
        except httpx.HTTPError as exc:
            raise UpstreamServiceError("System settings service unreachable") from exc
        finally:
            if self._http is None:
                await client.aclose()
        if resp.status_code != 200:
            raise UpstreamServiceError(f"System settings service returned {resp.status_code}")
        return resp.json().get("settings", {})

    async def get_raw_category(self, tenant_id: Any, category: str) -> RawCategory:
        key = settings_cache_key(tenant_id, category)
        cached = await self.redis.get(key)
        if cached is not None:
            return json.loads(cached)
        raw = await self.loader(str(tenant_id), category)
        await self.redis.setex(key, self.ttl, json.dumps(raw))
        return raw

    async def get_category(self, tenant_id: Any, category: str) -> dict[str, str]:
        raw = await self.get_raw_category(tenant_id, category)
        return {
            k: (self.cipher.decrypt(v["value"]) if v.get("is_secret") else v["value"])
            for k, v in raw.items()
        }

    async def get(self, tenant_id: Any, category: str, key: str, default: str | None = None,
                  *, required: bool = False) -> str | None:
        values = await self.get_category(tenant_id, category)
        value = values.get(key, default)
        if required and (value is None or value == ""):
            raise ConfigurationMissingError(f"Setting '{category}.{key}' is not configured for this tenant")
        return value

    async def require_category(self, tenant_id: Any, category: str, keys: list[str]) -> dict[str, str]:
        values = await self.get_category(tenant_id, category)
        missing = [k for k in keys if not values.get(k)]
        if missing:
            raise ConfigurationMissingError(f"Settings missing in '{category}': {', '.join(missing)}")
        return values

    async def get_dynamic_directory(self, tenant_id: Any, key: str, *, category: str = "storage_paths") -> Path:
        """Resolve a tenant storage directory from settings and ensure it exists."""
        value = await self.get(tenant_id, category, key, required=True)
        path = Path(value).expanduser()
        if not path.is_absolute():
            raise ConfigurationMissingError(f"Setting '{category}.{key}' must be an absolute path")
        path = path.resolve()
        os.makedirs(path, exist_ok=True)
        return path

    async def invalidate(self, tenant_id: Any, category: str) -> None:
        await self.redis.delete(settings_cache_key(tenant_id, category))


__all__ = [
    "DEFAULT_TTL_SECONDS",
    "DynamicConfigManager",
    "SettingsCipher",
    "settings_cache_key",
    "user_smtp_category",
]
