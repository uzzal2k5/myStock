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

from src.config.settings import Settings
from src.main import create_app

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
API = "/api/v1/procurement"


class FakeInventory:
    def __init__(self):
        self.calls = []

    async def provision_hardware(self, tenant_id, po_id, items):
        self.calls.append((tenant_id, po_id, items))
        return [str(uuid.uuid4()) for _ in items]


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
    settings = Settings(database_url=database.app_sqlalchemy_url, redis_url="redis://unused",
                        jwt_secret=TEST_JWT_SECRET, internal_service_token="internal-token-for-tests",
                        settings_encryption_key=key, system_service_url="http://system.test",
                        inventory_service_url="http://inventory.test", max_upload_bytes=1024 * 1024)
    app = create_app(settings, redis=redis, overrides={"config": config, "inventory": inventory})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://proc") as client:
            yield type("Env", (), {"client": client, "app": app, "redis": redis, "db": database, "root": storage_root,
                                   "inventory": inventory, "tokens": TokenService(TEST_JWT_SECRET)})


@pytest.fixture
async def client(env):
    return env.client


@pytest.fixture
async def tenant(env):
    tid = uuid.uuid4()
    return {"tenant_id": tid, "headers": await make_auth_headers(env.tokens, env.redis, tenant_id=tid)}


async def headers_with(env, tenant_id, permissions):
    return await make_auth_headers(env.tokens, env.redis, tenant_id=tenant_id, permissions=permissions)
