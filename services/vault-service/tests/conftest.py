import uuid
from pathlib import Path

import fakeredis.aioredis
import httpx
import pytest
from cryptography.fernet import Fernet
from tenant_auth import TokenService
from tenant_auth.testing import TEST_JWT_SECRET, make_auth_headers
from tenant_db.testing import create_test_database, drop_test_database

from app.core.settings import Settings
from app.main import create_app
from app.services.ports import Person

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
API = "/api/v1/vault"
class FakePeople:
    """In-memory stand-in for the Identity Service directory: tenant_id -> {user_id: Person}."""

    def __init__(self):
        self.people: dict[uuid.UUID, dict[uuid.UUID, Person]] = {}

    def add(self, tenant_id: uuid.UUID, user_id: uuid.UUID, name: str) -> uuid.UUID:
        self.people.setdefault(tenant_id, {})[user_id] = Person(user_id, name, f"{name.lower()}@example.com")
        return user_id

    async def list_people(self, tenant_id, q):
        return [p for p in self.people.get(tenant_id, {}).values() if not q or q.lower() in p.name.lower()]

    async def get_person(self, tenant_id, user_id):
        return self.people.get(tenant_id, {}).get(user_id)


MASTER_KEYS = f"k2:{Fernet.generate_key().decode()},k1:{Fernet.generate_key().decode()}"


@pytest.fixture(scope="session")
async def database():
    db = await create_test_database("vault", str(MIGRATIONS))
    yield db
    await drop_test_database(db)


@pytest.fixture(scope="session")
async def env(database):
    redis = fakeredis.aioredis.FakeRedis()
    settings = Settings(database_url=database.app_sqlalchemy_url, redis_url="redis://unused",
                        jwt_secret=TEST_JWT_SECRET, internal_service_token="internal-token-for-tests",
                        vault_master_keys=MASTER_KEYS, reveal_rate_limit_per_minute=3,
                        identity_service_url="http://identity.test")
    people = FakePeople()
    app = create_app(settings, redis=redis, people=people)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://vault") as client:
            yield type("Env", (), {"client": client, "app": app, "redis": redis, "db": database,
                                   "people": people, "tokens": TokenService(TEST_JWT_SECRET)})


@pytest.fixture
async def client(env):
    return env.client


@pytest.fixture
async def tenant(env):
    tid = uuid.uuid4()
    return {"tenant_id": tid, "headers": await make_auth_headers(env.tokens, env.redis, tenant_id=tid)}


async def headers_with(env, tenant_id, permissions, *, tenant_role=None, user_id=None):
    return await make_auth_headers(env.tokens, env.redis, tenant_id=tenant_id, permissions=permissions,
                                   tenant_role=tenant_role, user_id=user_id)


async def headers_for(env, tenant_id, tenant_role, name, user_id=None):
    """Headers for a member with the given tenant role, as the Identity Service would issue them."""
    from tenant_auth import effective_permissions, flatten, read_only_matrix

    user_id = user_id or uuid.uuid4()
    env.people.add(tenant_id, user_id, name)
    perms = effective_permissions(tenant_role, flatten(read_only_matrix()))
    headers = await make_auth_headers(env.tokens, env.redis, tenant_id=tenant_id, user_id=user_id,
                                      permissions=perms, tenant_role=tenant_role, email=f"{name.lower()}@example.com")
    return headers, user_id
