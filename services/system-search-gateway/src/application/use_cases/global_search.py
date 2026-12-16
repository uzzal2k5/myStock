"""Unified tenant-scoped search (FR-SRCH-01) and the indexer event handler."""

from __future__ import annotations

import uuid
from typing import Any

from common_errors import BadRequestError

from ...domain.entities.tenant_setting import SearchDocument, SearchHit
from ...domain.repositories.interfaces import SearchIndex

MODULES = {"virtual_machines", "hardware_assets", "licenses_subscriptions", "domains_certificates",
           "procurement_records", "emails"}


class GlobalSearch:
    def __init__(self, index: SearchIndex):
        self.index = index

    async def execute(self, tenant_id: uuid.UUID, query: str, modules: list[str] | None,
                      limit: int) -> tuple[list[SearchHit], int, int]:
        query = query.strip()
        if not query:
            raise BadRequestError("q must not be empty")
        if modules:
            unknown = set(modules) - MODULES
            if unknown:
                raise BadRequestError(f"Unknown modules: {', '.join(sorted(unknown))}")
        return await self.index.search(tenant_id, query, modules, limit)


class SearchIndexer:
    def __init__(self, index: SearchIndex):
        self.index = index

    async def handle(self, tenant_id: str, payload: dict[str, Any]) -> None:
        module, record_id = payload.get("module"), payload.get("record_id")
        if module not in MODULES or not record_id:
            return
        tid = uuid.UUID(tenant_id)
        if payload.get("action") == "delete":
            await self.index.delete(tid, module, record_id)
            return
        await self.index.upsert(SearchDocument(tenant_id=tid, module=module, record_id=str(record_id),
                                               title=str(payload.get("title") or "")[:500],
                                               highlight=str(payload.get("highlight") or "")[:500],
                                               text=str(payload.get("text") or "")[:20000]))
