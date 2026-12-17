import tempfile
import uuid
from pathlib import Path

import fakeredis.aioredis
import httpx
import pytest
from cryptography.fernet import Fernet
from dynamic_config import DynamicConfigManager, SettingsCipher
from tenant_auth import TokenService
from tenant_auth.testing import TEST_JWT_SECRET, make_auth_headers
from tenant_db.testing import create_test_database, drop_test_database

from app.core.settings import Settings
from app.main import create_app

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
API = "/api/v1/procurement"


class FakeInventory:
    def __init__(self):
        self.calls = []

    async def provision_hardware(self, tenant_id, po_id, items):
        self.calls.append((tenant_id, po_id, items))
        return [str(uuid.uuid4()) for _ in items]


class FakePeople:
    """Identity directory stand-in: every tenant has these active people (plus the signed-in user)."""

    def __init__(self):
        self.people = {}

    def add(self, name):
        uid = uuid.uuid4()
        self.people[uid] = name
        return uid

    async def list_people(self, tenant_id, q):
        from app.models.procurement_record import Person
        return [Person(u, n) for u, n in self.people.items() if not q or q.lower() in n.lower()]

    async def get_person(self, tenant_id, user_id):
        from app.models.procurement_record import Person
        return Person(user_id, self.people[user_id]) if user_id in self.people else None


@pytest.fixture(scope="session")
async def database():
    db = await create_test_database("procurement", str(MIGRATIONS))
    yield db
    await drop_test_database(db)


@pytest.fixture(scope="session")
async def env(database):
    redis = fakeredis.aioredis.FakeRedis()
    storage_root = tempfile.mkdtemp(prefix="quotes-")
    key = Fernet.generate_key().decode()

    async def loader(tenant_id, category):
        if category == "storage_paths":
            return {"procurement_quotes_dir": {"value": f"{storage_root}/{tenant_id}", "is_secret": False}}
        return {}

    config = DynamicConfigManager(redis, SettingsCipher(key), loader=loader)
    inventory = FakeInventory()
    people = FakePeople()
    settings = Settings(database_url=database.app_sqlalchemy_url, redis_url="redis://unused",
                        jwt_secret=TEST_JWT_SECRET, internal_service_token="internal-token-for-tests",
                        settings_encryption_key=key, system_service_url="http://system.test",
                        inventory_service_url="http://inventory.test",
                        identity_service_url="http://identity.test", max_upload_bytes=1024 * 1024)
    app = create_app(settings, redis=redis, overrides={"config": config, "inventory": inventory,
                                                                     "people": people})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://proc") as client:
            yield type("Env", (), {"client": client, "app": app, "redis": redis, "db": database, "root": storage_root,
                                   "inventory": inventory, "people": people, "tokens": TokenService(TEST_JWT_SECRET)})


@pytest.fixture
async def client(env):
    return env.client


@pytest.fixture
async def tenant(env):
    tid = uuid.uuid4()
    return {"tenant_id": tid, "headers": await make_auth_headers(env.tokens, env.redis, tenant_id=tid)}


async def headers_with(env, tenant_id, permissions, user_id=None, email="tester@example.com"):
    return await make_auth_headers(env.tokens, env.redis, tenant_id=tenant_id, permissions=permissions,
                                   user_id=user_id, email=email)
