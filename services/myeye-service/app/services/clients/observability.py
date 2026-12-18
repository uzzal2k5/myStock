"""Read-mostly HTTP clients for Prometheus, Alertmanager and Loki."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import httpx
from common_errors import ConfigurationMissingError, UpstreamServiceError


class _Base:
    name = "upstream"

    def __init__(self, base_url: str | None, client: httpx.AsyncClient, timeout: float = 10.0):
        self.base_url = (base_url or "").rstrip("/")
        self.client = client
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.base_url)

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        if not self.base_url:
            raise ConfigurationMissingError(f"{self.name} URL is not configured")
        try:
            resp = await self.client.request(method, self.base_url + path, timeout=self.timeout, **kwargs)
        except httpx.HTTPError as exc:
            raise UpstreamServiceError(f"{self.name} is unreachable: {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            raise UpstreamServiceError(f"{self.name} returned HTTP {resp.status_code}: {resp.text[:300]}")
        return resp.json() if resp.content else None


class PrometheusClient(_Base):
    name = "Prometheus"

    async def instant(self, query: str) -> list[dict[str, Any]]:
        body = await self._request("GET", "/api/v1/query", params={"query": query})
        return body.get("data", {}).get("result", [])

    async def range(self, query: str, start: datetime, end: datetime, step: int) -> list[dict[str, Any]]:
        body = await self._request("GET", "/api/v1/query_range", params={
            "query": query, "start": start.timestamp(), "end": end.timestamp(), "step": step})
        return body.get("data", {}).get("result", [])

    async def targets(self) -> list[dict[str, Any]]:
        body = await self._request("GET", "/api/v1/targets", params={"state": "active"})
        return body.get("data", {}).get("activeTargets", [])


class AlertmanagerClient(_Base):
    name = "Alertmanager"

    async def alerts(self, *, active: bool = True, silenced: bool = True) -> list[dict[str, Any]]:
        return await self._request("GET", "/api/v2/alerts", params={
            "active": str(active).lower(), "silenced": str(silenced).lower(), "inhibited": "true"}) or []

    async def silences(self) -> list[dict[str, Any]]:
        return await self._request("GET", "/api/v2/silences") or []

    async def create_silence(self, matchers: list[dict[str, Any]], starts: datetime, ends: datetime,
                             created_by: str, comment: str) -> str:
        body = await self._request("POST", "/api/v2/silences", json={
            "matchers": matchers, "startsAt": starts.isoformat(), "endsAt": ends.isoformat(),
            "createdBy": created_by, "comment": comment})
        return body.get("silenceID", "")

    async def expire_silence(self, silence_id: str) -> None:
        await self._request("DELETE", f"/api/v2/silence/{silence_id}")


class LokiClient(_Base):
    name = "Loki"

    async def query_range(self, logql: str, start: datetime, end: datetime, limit: int,
                          direction: str = "backward") -> list[dict[str, Any]]:
        body = await self._request("GET", "/loki/api/v1/query_range", params={
            "query": logql, "start": int(start.timestamp() * 1e9), "end": int(end.timestamp() * 1e9),
            "limit": limit, "direction": direction})
        lines: list[dict[str, Any]] = []
        for stream in body.get("data", {}).get("result", []):
            labels = stream.get("stream", {})
            for ts, line in stream.get("values", []):
                entry: dict[str, Any] = {
                    "ts": datetime.fromtimestamp(int(ts) / 1e9, timezone.utc).isoformat(),
                    "service": labels.get("service") or labels.get("container") or labels.get("app"),
                    "level": labels.get("level"), "labels": labels, "line": line, "message": None,
                    "correlation_id": None}
                try:
                    parsed = json.loads(line)
                    if isinstance(parsed, dict):
                        entry["level"] = entry["level"] or parsed.get("level")
                        entry["message"] = parsed.get("msg") or parsed.get("message")
                        entry["correlation_id"] = parsed.get("correlation_id")
                except ValueError:
                    pass
                lines.append(entry)
        lines.sort(key=lambda e: e["ts"], reverse=direction == "backward")
        return lines[:limit]

    async def label_values(self, label: str) -> list[str]:
        body = await self._request("GET", f"/loki/api/v1/label/{label}/values")
        return sorted(body.get("data", []))
