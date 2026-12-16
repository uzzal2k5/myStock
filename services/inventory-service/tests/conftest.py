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
from src.main import create_app

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
INTERNAL_TOKEN = "internal-token-for-tests"
API = "/api/v1/inventory"


@pytest.fixture(scope="session")
async def database():
    db = await create_test_database("inventory", str(MIGRATIONS))
    yield db
    await drop_test_database(db)


@pytest.fixture(scope="session")
async def env(database):
    redis = fakeredis.aioredis.FakeRedis()
    settings = Settings(database_url=database.app_sqlalchemy_url, redis_url="redis://unused",
                        jwt_secret=TEST_JWT_SECRET, internal_service_token=INTERNAL_TOKEN,
                        inventory_encryption_key=Fernet.generate_key().decode())
    app = create_app(settings, redis=redis)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://inv") as client:
            yield type("Env", (), {"client": client, "app": app, "redis": redis, "db": database,
                                   "tokens": TokenService(TEST_JWT_SECRET)})


@pytest.fixture
async def client(env):
    return env.client


@pytest.fixture
async def tenant(env):
    """Fresh tenant + full-access headers for each test."""
    tid = uuid.uuid4()
    return {"tenant_id": tid, "headers": await make_auth_headers(env.tokens, env.redis, tenant_id=tid)}


async def headers_with(env, tenant_id, permissions):
    return await make_auth_headers(env.tokens, env.redis, tenant_id=tenant_id, permissions=permissions)
