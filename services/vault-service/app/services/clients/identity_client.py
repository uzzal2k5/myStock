"""HTTP client for the Identity Service internal user directory (service-to-service token)."""

from __future__ import annotations

import uuid

import httpx
from common_errors import UpstreamServiceError

from app.services.ports import Person


def _person(u: dict) -> Person:
    email = u.get("email") or ""
    return Person(user_id=uuid.UUID(u["user_id"]), name=(u.get("full_name") or "").strip() or email, email=email)


class HttpPeopleDirectory:
    def __init__(self, base_url: str, internal_token: str, http: httpx.AsyncClient | None = None):
        self.base_url = base_url.rstrip("/")
        self.internal_token = internal_token
        self.http = http

    async def _get(self, tenant_id: uuid.UUID, path: str, params: dict | None = None) -> httpx.Response:
        client = self.http or httpx.AsyncClient(timeout=10.0)
        try:
            return await client.get(f"{self.base_url}{path}", params=params,
                                    headers={"X-Internal-Token": self.internal_token, "X-Tenant-ID": str(tenant_id)})
        except httpx.HTTPError as exc:
            raise UpstreamServiceError("Identity service unreachable") from exc
        finally:
            if self.http is None:
                await client.aclose()

    async def list_people(self, tenant_id: uuid.UUID, q: str | None) -> list[Person]:
        params = {"limit": 200, **({"q": q} if q else {})}
        resp = await self._get(tenant_id, "/internal/v1/users", params)
        if resp.status_code != 200:
            raise UpstreamServiceError(f"Identity service refused the user list ({resp.status_code})")
        return [_person(u) for u in resp.json()]

    async def get_person(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> Person | None:
        resp = await self._get(tenant_id, f"/internal/v1/users/{user_id}")
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise UpstreamServiceError(f"Identity service refused the user lookup ({resp.status_code})")
        body = resp.json()
        if str(body.get("tenant_id")) != str(tenant_id) or not body.get("is_active", True):
            return None
        return _person(body)
