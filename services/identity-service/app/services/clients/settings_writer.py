"""Saves sign-in methods through the System gateway's internal API (it owns tenant settings,
encrypts secrets, enforces one active method and writes the configuration audit log)."""

from __future__ import annotations

import uuid

import httpx
from common_errors import BadRequestError, UpstreamServiceError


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
                headers={"X-Internal-Token": self.token, "X-Tenant-ID": str(tenant_id)},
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
