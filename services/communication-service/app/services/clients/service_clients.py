"""Internal HTTP clients for Identity (directory) and Inventory (expiring items)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from common_errors import UpstreamServiceError


class _InternalClient:
    def __init__(self, base_url: str, internal_token: str, http: httpx.AsyncClient | None = None):
        self.base_url = base_url.rstrip("/")
        self.token = internal_token
        self.http = http

    async def _get(self, path: str, tenant_id: uuid.UUID | None = None, params: dict | None = None) -> httpx.Response:
        headers = {"X-Internal-Token": self.token}
        if tenant_id:
            headers["X-Tenant-ID"] = str(tenant_id)
        client = self.http or httpx.AsyncClient(timeout=10.0)
        try:
            return await client.get(f"{self.base_url}{path}", headers=headers, params=params)
        except httpx.HTTPError as exc:
            raise UpstreamServiceError(f"{self.base_url} unreachable") from exc
        finally:
            if self.http is None:
                await client.aclose()


class IdentityDirectoryClient(_InternalClient):
    async def active_tenant_ids(self) -> list[uuid.UUID]:
        resp = await self._get("/internal/v1/tenants/active")
        if resp.status_code != 200:
            raise UpstreamServiceError(f"Identity service returned {resp.status_code}")
        return [uuid.UUID(t["tenant_id"]) for t in resp.json()]

    async def user_email(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
        resp = await self._get(f"/internal/v1/users/{user_id}", tenant_id)
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise UpstreamServiceError(f"Identity service returned {resp.status_code}")
        data = resp.json()
        return data["email"] if data.get("is_active") else None

    async def active_users(self, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        resp = await self._get("/internal/v1/users", tenant_id, {"limit": 500})
        if resp.status_code != 200:
            raise UpstreamServiceError(f"Identity service returned {resp.status_code}")
        return [{"user_id": u["user_id"], "email": u["email"]} for u in resp.json()]


class InventoryExpiryClient(_InternalClient):
    async def expiring(self, tenant_id: uuid.UUID, days: int) -> list[dict[str, Any]]:
        resp = await self._get("/internal/v1/expiring", tenant_id, {"days": days})
        if resp.status_code != 200:
            raise UpstreamServiceError(f"Inventory service returned {resp.status_code}")
        return resp.json()["items"]
