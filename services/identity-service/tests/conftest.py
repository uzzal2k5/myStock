import uuid
from pathlib import Path

import fakeredis.aioredis
import httpx
import pytest
from cryptography.fernet import Fernet
from tenant_auth.testing import TEST_JWT_SECRET
from tenant_db.testing import create_test_database, drop_test_database

from src.application.services.password_hasher import PasswordHasher
from src.config.settings import Settings
from src.main import create_app

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
PLATFORM_KEY = "platform-admin-key-for-tests"
INTERNAL_TOKEN = "internal-token-for-tests"
ADMIN_PASSWORD = "Str0ng!AdminPassword#2026"


class FakeDirectory:
    """Stands in for AD/LDAP: accepts any (email, password) pair registered here."""

    def __init__(self):
        self.accounts: dict[str, str] = {}

    async def authenticate(self, tenant_id, provider, email, password):
        return bool(password) and self.accounts.get(email) == password


class FakeOidc:
    def __init__(self):
        self.email = "sso.user@acme.com"

    async def authorization_url(self, tenant_id, provider, state, code_challenge):
        return f"https://idp.acme.com/authorize?state={state}&code_challenge={code_challenge}"

    async def fetch_user_email(self, tenant_id, provider, code, code_verifier):
        assert code_verifier
        return self.email


class FakeConfig:
    def __init__(self):
        self.values: dict[str, dict[str, str]] = {}

    async def get_category(self, tenant_id, category):
        return self.values.get(category, {})


@pytest.fixture(scope="session")
async def database():
    db = await create_test_database("identity", str(MIGRATIONS))
    yield db
    await drop_test_database(db)


@pytest.fixture(scope="session")
async def env(database):
    redis = fakeredis.aioredis.FakeRedis()
    settings = Settings(
        database_url=database.app_sqlalchemy_url,
        redis_url="redis://unused",
        jwt_secret=TEST_JWT_SECRET,
        internal_service_token=INTERNAL_TOKEN,
        platform_admin_key=PLATFORM_KEY,
        settings_encryption_key=Fernet.generate_key().decode(),
        system_service_url="http://system-service.test",
    )
    directory, oidc, config = FakeDirectory(), FakeOidc(), FakeConfig()
    app = create_app(settings, redis=redis, overrides={
        "directory": directory, "oidc": oidc, "config": config, "hasher": PasswordHasher(rounds=4)})
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://identity") as client:
            yield type("Env", (), {"client": client, "app": app, "redis": redis, "directory": directory,
                                   "oidc": oidc, "config": config, "db": database})


@pytest.fixture
async def client(env):
    return env.client


async def onboard(client, subdomain: str | None = None) -> dict:
    subdomain = subdomain or f"t{uuid.uuid4().hex[:10]}"
    resp = await client.post(
        "/api/v1/identity/tenants",
        headers={"X-Platform-Admin-Key": PLATFORM_KEY},
        json={"name": f"Tenant {subdomain}", "subdomain": subdomain, "admin_full_name": "Sarah Jenkins",
              "admin_email": f"admin@{subdomain}.com", "admin_password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def login(client, tenant_id: str, email: str, password: str, provider: str = "local") -> httpx.Response:
    return await client.post("/api/v1/identity/auth/login", headers={"X-Tenant-ID": tenant_id},
                             json={"email": email, "password": password, "provider": provider})


async def admin_headers(client, tenant: dict) -> dict:
    resp = await login(client, tenant["tenant_id"], f"admin@{tenant['subdomain']}.com", ADMIN_PASSWORD)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}", "X-Tenant-ID": tenant["tenant_id"]}
