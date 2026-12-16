import uuid

import pytest
from elasticsearch import NotFoundError

from src.domain.entities.tenant_setting import SearchDocument
from src.domain.value_objects.setting_rules import SettingRuleViolation, validate_setting
from src.infrastructure.clients.elasticsearch_index import ElasticsearchSearchIndex, build_query


def test_query_always_filters_tenant_and_never_uses_query_string():
    tid = uuid.uuid4()
    q = build_query(tid, "*", None)
    assert q["bool"]["filter"][0] == {"term": {"tenant_id": str(tid)}}
    assert "query_string" not in str(q) and "wildcard" not in str(q)
    q2 = build_query(tid, "acme", ["emails"])
    assert {"terms": {"module": ["emails"]}} in q2["bool"]["filter"]


class FakeIndices:
    def __init__(self):
        self.created = False

    async def exists(self, index):
        return self.created

    async def create(self, index, mappings):
        self.created = True


class FakeES:
    def __init__(self, tenant):
        self.indices = FakeIndices()
        self.calls = []
        self.tenant = tenant

    async def index(self, **kw):
        self.calls.append(("index", kw))

    async def delete(self, **kw):
        self.calls.append(("delete", kw))
        raise NotFoundError("missing", meta=None, body=None)

    async def search(self, **kw):
        self.calls.append(("search", kw))
        return {"took": 7, "hits": {"total": {"value": 2}, "hits": [
            {"_score": 1.0, "_source": {"tenant_id": str(self.tenant), "module": "emails", "record_id": "1",
                                        "title": "t", "highlight": "h"}},
            {"_score": 0.5, "_source": {"tenant_id": "someone-else", "module": "emails", "record_id": "2",
                                        "title": "leak", "highlight": ""}}]}}


async def test_es_adapter_routing_and_defence_in_depth():
    tid = uuid.uuid4()
    es = FakeES(tid)
    idx = ElasticsearchSearchIndex(es, "platform-search")
    await idx.ensure_index()
    assert es.indices.created
    await idx.upsert(SearchDocument(tenant_id=tid, module="emails", record_id="1", title="t"))
    assert es.calls[0][1]["routing"] == str(tid) and es.calls[0][1]["id"] == f"{tid}:emails:1"
    await idx.delete(tid, "emails", "1")  # NotFound swallowed
    hits, total, took = await idx.search(tid, "t", None, 10)
    assert [h.record_id for h in hits] == ["1"] and total == 2 and took == 7


@pytest.mark.parametrize("cat,key,value,secret", [
    ("storage_paths", "x", "rel", False), ("smtp", "api_key", "v", False), ("urls", "home_url", "ftp://x", False)])
def test_setting_rules(cat, key, value, secret):
    with pytest.raises(SettingRuleViolation):
        validate_setting(cat, key, value, secret)
