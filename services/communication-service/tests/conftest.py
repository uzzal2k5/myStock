import tempfile
import uuid
from datetime import date, timedelta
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
API = "/api/v1/communications"


class FakeTransport:
    def __init__(self):
        self.sent = []
        self.fail = False

    async def sender_address(self, tenant_id, user_id=None):
        return "it-ops@acme.com"

    async def send(self, tenant_id, message, user_id=None):
        if self.fail:
            raise ConnectionRefusedError("smtp down")
        self.sent.append((tenant_id, message))


class FakeReader:
    def __init__(self):
        self.messages: list[bytes] = []

    async def fetch_unseen(self, tenant_id, limit):
        out, self.messages = self.messages[:limit], self.messages[limit:]
        return out


class FakeDirectory:
    def __init__(self):
        self.tenants: list[uuid.UUID] = []
        self.users: dict[uuid.UUID, str] = {}

    async def active_tenant_ids(self):
        return list(self.tenants)

    async def user_email(self, tenant_id, user_id):
        return self.users.get(user_id)

    async def active_users(self, tenant_id):
        return [{"user_id": str(uid), "email": email} for uid, email in self.users.items()]


class FakeInventory:
    def __init__(self):
        self.items: dict[uuid.UUID, list] = {}

    async def expiring(self, tenant_id, days):
        return self.items.get(tenant_id, [])


def expiring_item(days=15):
    return {"module": "domains_certificates", "record_id": str(uuid.uuid4()), "title": "*.acme.com (SSL/TLS)",
            "kind": "ssl_tls", "expiry_date": str(date.today() + timedelta(days=days)), "days_remaining": days}


@pytest.fixture(scope="session")
async def database():
    db = await create_test_database("comms", str(MIGRATIONS))
    yield db
    await drop_test_database(db)


@pytest.fixture(scope="session")
async def env(database):
    redis = fakeredis.aioredis.FakeRedis()
    root = tempfile.mkdtemp(prefix="attachments-")
    key = Fernet.generate_key().decode()

    async def loader(tenant_id, category):
        if category == "storage_paths":
            return {"email_attachments_dir": {"value": f"{root}/{tenant_id}", "is_secret": False}}
        if category == "alerts":
            return {"expiry_warning_days": {"value": "30", "is_secret": False},
                    "notification_emails": {"value": "it-admins@acme.com, cio@acme.com", "is_secret": False}}
        return {}

    fakes = {"config": DynamicConfigManager(redis, SettingsCipher(key), loader=loader),
             "transport": FakeTransport(), "reader": FakeReader(), "directory": FakeDirectory(),
             "inventory": FakeInventory()}
    settings = Settings(database_url=database.app_sqlalchemy_url, redis_url="redis://unused",
                        jwt_secret=TEST_JWT_SECRET, internal_service_token="internal-token-for-tests",
                        settings_encryption_key=key, system_service_url="http://system.test",
                        identity_service_url="http://identity.test", inventory_service_url="http://inventory.test",
                        max_attachment_bytes=1024 * 1024)
    app = create_app(settings, redis=redis, overrides=fakes)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://comms") as client:
            yield type("Env", (), {"client": client, "app": app, "redis": redis, "db": database, "root": root,
                                   "tokens": TokenService(TEST_JWT_SECRET), **fakes})


@pytest.fixture
async def client(env):
    return env.client


@pytest.fixture
async def tenant(env):
    tid = uuid.uuid4()
    return {"tenant_id": tid, "headers": await make_auth_headers(env.tokens, env.redis, tenant_id=tid)}


async def headers_with(env, tenant_id, permissions):
    return await make_auth_headers(env.tokens, env.redis, tenant_id=tenant_id, permissions=permissions)
