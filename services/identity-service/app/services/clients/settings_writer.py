"""Saves sign-in methods through the System gateway's internal API (it owns tenant settings,
encrypts secrets, enforces one active method and writes the configuration audit log)."""

from __future__ import annotations

import uuid

import httpx
from common_errors import BadRequestError, UpstreamServiceError
from platform_logger import request_context


def _source_headers() -> dict[str, str]:
    """Pass the browser's IP, user agent and correlation ID on, so the gateway's audit entry shows them."""
    ctx = request_context()
    names = {"source_ip": "X-Forwarded-For", "user_agent": "User-Agent", "correlation_id": "X-Correlation-ID"}
    return {header: ctx[key] for key, header in names.items() if ctx[key]}


class HttpSettingsWriter:
    def __init__(self, system_service_url: str, internal_token: str, http: httpx.AsyncClient | None = None):
        self.base = system_service_url.rstrip("/")
        self.token = internal_token
        self.http = http

    async def save_signin(self, tenant_id: uuid.UUID, category: str, values: dict[str, str], remove: list[str],
                          actor_id: uuid.UUID, actor_email: str | None) -> None:
        client = self.http or httpx.AsyncClient(timeout=10.0)
        try:
            resp = await client.put(
                f"{self.base}/internal/v1/settings/{category}",
                headers={"X-Internal-Token": self.token, "X-Tenant-ID": str(tenant_id), **_source_headers()},
                json={"values": values, "remove": remove, "actor_id": str(actor_id), "actor_email": actor_email})
        except httpx.HTTPError as exc:
            raise UpstreamServiceError("System settings service unreachable") from exc
        finally:
            if self.http is None:
                await client.aclose()
        if resp.status_code == 400:
            raise BadRequestError((resp.json() or {}).get("detail") or "Invalid sign-in settings")
        if resp.status_code != 200:
            raise UpstreamServiceError(f"System settings service returned {resp.status_code}")
