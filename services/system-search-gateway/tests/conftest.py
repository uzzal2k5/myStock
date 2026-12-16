import uuid
from pathlib import Path

import fakeredis.aioredis
import httpx
import pytest
from cryptography.fernet import Fernet
from tenant_auth import TokenService
from tenant_auth.testing import TEST_JWT_SECRET, make_auth_headers
from tenant_db.testing import create_test_database, drop_test_database

from src.config.settings import Settings
from src.domain.entities.tenant_setting import SearchHit
from src.domain.repositories.interfaces import SearchIndex
from src.main import create_app

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
API = "/api/v1/system"
INTERNAL = "internal-token-for-tests"
KEY = Fernet.generate_key().decode()


class InMemorySearchIndex(SearchIndex):
    """Mirrors the ES adapter contract: every search is filtered by tenant_id."""

    def __init__(self):
        self.docs = {}

    async def upsert(self, doc):
        self.docs[(doc.tenant_id, doc.module, doc.record_id)] = doc

    async def delete(self, tenant_id, module, record_id):
        self.docs.pop((tenant_id, module, record_id), None)

    async def search(self, tenant_id, query, modules, limit):
        q = query.lower()
        hits = [SearchHit(d.module, d.record_id, d.title, d.highlight) for (t, m, _), d in self.docs.items()
                if t == tenant_id and (not modules or m in modules)
                and (q in d.title.lower() or q in d.text.lower())]
        return hits[:limit], len(hits), 1


@pytest.fixture(scope="session")
async def database():
    db = await create_test_database("system", str(MIGRATIONS))
    yield db
    await drop_test_database(db)


@pytest.fixture(scope="session")
async def env(database):
    redis = fakeredis.aioredis.FakeRedis()
    index = InMemorySearchIndex()
    settings = Settings(database_url=database.app_sqlalchemy_url, redis_url="redis://unused",
                        jwt_secret=TEST_JWT_SECRET, internal_service_token=INTERNAL,
                        settings_encryption_key=KEY, elasticsearch_url="http://es.test:9200")
    app = create_app(settings, redis=redis, overrides={"index": index})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://sys") as client:
            yield type("Env", (), {"client": client, "app": app, "redis": redis, "db": database, "index": index,
                                   "tokens": TokenService(TEST_JWT_SECRET)})


@pytest.fixture
async def client(env):
    return env.client


@pytest.fixture
async def tenant(env):
    tid = uuid.uuid4()
    return {"tenant_id": tid, "headers": await make_auth_headers(env.tokens, env.redis, tenant_id=tid)}


async def headers_with(env, tenant_id, permissions):
    return await make_auth_headers(env.tokens, env.redis, tenant_id=tenant_id, permissions=permissions)
