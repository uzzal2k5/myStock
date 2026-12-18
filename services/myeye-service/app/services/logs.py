"""Centralised log search (Loki) with safe LogQL building: service, level, text, correlation ID."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from common_errors import BadRequestError

from app.services.clients.observability import LokiClient

_LABEL_VALUE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
MAX_WINDOW = timedelta(days=7)


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def build_logql(*, services: list[str], levels: list[str], contains: str | None, correlation_id: str | None,
                exclude: str | None = None, regex: str | None = None) -> str:
    for s in services:
        if not _LABEL_VALUE.match(s):
            raise BadRequestError(f"Invalid service name {s!r}")
    bad = [lv for lv in levels if lv.upper() not in LEVELS]
    if bad:
        raise BadRequestError(f"Unknown log levels {bad}")
    # Names are limited to [A-Za-z0-9_.-]: only "." is special in the regex. LogQL strings are Go
    # strings, so the regex backslash itself is escaped ("\\." in the query); re.escape would emit
    # "\-", which Loki rejects as an invalid escape.
    alternatives = "|".join(s.replace(".", "\\\\.") for s in services)
    selector = [f'service=~"{alternatives}"' if services else 'service=~".+"']
    if levels:
        upper = {lv.upper() for lv in levels}
        if "WARNING" in upper:
            upper.add("WARN")
        selector.append(f'level=~"(?i){"|".join(sorted(upper))}"')
    query = "{" + ", ".join(selector) + "}"
    if correlation_id:
        if not _LABEL_VALUE.match(correlation_id):
            raise BadRequestError("Invalid correlation ID")
        query += f" |= {_quote(correlation_id)}"
    if contains:
        query += f" |= {_quote(contains[:200])}"
    if exclude:
        query += f" != {_quote(exclude[:200])}"
    if regex:
        try:
            re.compile(regex)
        except re.error as exc:
            raise BadRequestError("Invalid regular expression") from exc
        query += f" |~ {_quote(regex[:200])}"
    return query


class LogService:
    def __init__(self, loki: LokiClient):
        self.loki = loki

    async def search(self, *, services: list[str], levels: list[str], contains: str | None,
                     correlation_id: str | None, exclude: str | None, regex: str | None,
                     start: datetime | None, end: datetime | None, limit: int) -> dict[str, Any]:
        end = end or datetime.now(timezone.utc)
        start = start or end - timedelta(hours=1)
        if end <= start:
            raise BadRequestError("'end' must be after 'start'")
        if end - start > MAX_WINDOW:
            raise BadRequestError("Search at most 7 days at a time")
        query = build_logql(services=services, levels=levels, contains=contains, correlation_id=correlation_id,
                            exclude=exclude, regex=regex)
        lines = await self.loki.query_range(query, start, end, limit)
        return {"query": query, "from": start, "to": end, "count": len(lines), "lines": lines}

    async def services(self) -> list[str]:
        return await self.loki.label_values("service")
