"""Elasticsearch adapter. Every query carries a mandatory ``term`` filter on tenant_id (TC-SEC-07)
and documents are routed by tenant_id so one tenant's data lives on a predictable shard."""

from __future__ import annotations

import uuid
from typing import Any

from common_errors import UpstreamServiceError
from elasticsearch import NotFoundError as EsNotFoundError

from ...domain.entities.tenant_setting import SearchDocument, SearchHit
from ...domain.repositories.interfaces import SearchIndex

MAPPINGS = {
    "properties": {
        "tenant_id": {"type": "keyword"},
        "module": {"type": "keyword"},
        "record_id": {"type": "keyword"},
        "title": {"type": "text", "fields": {"raw": {"type": "keyword"}}},
        "highlight": {"type": "text"},
        "text": {"type": "text"},
    }
}


def doc_id(tenant_id: uuid.UUID, module: str, record_id: str) -> str:
    return f"{tenant_id}:{module}:{record_id}"


def build_query(tenant_id: uuid.UUID, query: str, modules: list[str] | None) -> dict[str, Any]:
    """multi_match never interprets ``*`` or ``?`` as wildcards (unlike query_string)."""
    filters: list[dict[str, Any]] = [{"term": {"tenant_id": str(tenant_id)}}]
    if modules:
        filters.append({"terms": {"module": modules}})
    return {
        "bool": {
            "filter": filters,
            "must": [{"multi_match": {"query": query, "fields": ["title^3", "highlight", "text"],
                                      "type": "best_fields", "fuzziness": "AUTO", "operator": "and"}}],
            "should": [{"match_phrase_prefix": {"title": {"query": query}}}],
        }
    }


class ElasticsearchSearchIndex(SearchIndex):
    def __init__(self, client: Any, index: str):
        self.es = client
        self.index = index

    async def ensure_index(self) -> None:
        if not await self.es.indices.exists(index=self.index):
            await self.es.indices.create(index=self.index, mappings=MAPPINGS)

    async def upsert(self, doc: SearchDocument) -> None:
        await self.es.index(index=self.index, id=doc_id(doc.tenant_id, doc.module, doc.record_id),
                            routing=str(doc.tenant_id), document={
                                "tenant_id": str(doc.tenant_id), "module": doc.module, "record_id": doc.record_id,
                                "title": doc.title, "highlight": doc.highlight, "text": doc.text})

    async def delete(self, tenant_id: uuid.UUID, module: str, record_id: str) -> None:
        try:
            await self.es.delete(index=self.index, id=doc_id(tenant_id, module, record_id), routing=str(tenant_id))
        except EsNotFoundError:
            pass  # already gone

    async def search(self, tenant_id: uuid.UUID, query: str, modules: list[str] | None,
                     limit: int) -> tuple[list[SearchHit], int, int]:
        try:
            resp = await self.es.search(index=self.index, routing=str(tenant_id),
                                        query=build_query(tenant_id, query, modules), size=limit,
                                        source_includes=["tenant_id", "module", "record_id", "title", "highlight"])
        except Exception as exc:
            raise UpstreamServiceError("Search backend unavailable") from exc
        hits = []
        for h in resp["hits"]["hits"]:
            src = h["_source"]
            if src.get("tenant_id") != str(tenant_id):  # defence in depth
                continue
            hits.append(SearchHit(module=src["module"], record_id=src["record_id"], title=src["title"],
                                  highlight=src.get("highlight", ""), score=h.get("_score") or 0.0))
        total = resp["hits"]["total"]["value"] if isinstance(resp["hits"]["total"], dict) else resp["hits"]["total"]
        return hits, int(total), int(resp.get("took", 0))
