"""HTTP client for the Core Inventory Service internal API (service-to-service token)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from common_errors import UpstreamServiceError


class HttpInventoryGateway:
    def __init__(self, base_url: str, internal_token: str, http: httpx.AsyncClient | None = None):
        self.base_url = base_url.rstrip("/")
        self.internal_token = internal_token
        self.http = http

    async def provision_hardware(self, tenant_id: uuid.UUID, po_id: uuid.UUID,
                                 items: list[dict[str, Any]]) -> list[str]:
        client = self.http or httpx.AsyncClient(timeout=15.0)
        try:
            resp = await client.post(f"{self.base_url}/internal/v1/hardware/bulk",
                                     headers={"X-Internal-Token": self.internal_token, "X-Tenant-ID": str(tenant_id)},
                                     json={"po_id": str(po_id), "items": items})
        except httpx.HTTPError as exc:
            raise UpstreamServiceError("Inventory service unreachable") from exc
        finally:
            if self.http is None:
                await client.aclose()
        if resp.status_code != 201:
            raise UpstreamServiceError(f"Inventory service rejected provisioning ({resp.status_code})")
        return [str(i) for i in resp.json()["hardware_ids"]]
