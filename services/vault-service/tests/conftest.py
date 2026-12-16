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
API = "/api/v1/vault"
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
                        vault_master_keys=MASTER_KEYS, reveal_rate_limit_per_minute=3)
    app = create_app(settings, redis=redis)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://vault") as client:
            yield type("Env", (), {"client": client, "app": app, "redis": redis, "db": database,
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
