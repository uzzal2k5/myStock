import uuid
from pathlib import Path

import fakeredis.aioredis
import httpx
import pytest
from cryptography.fernet import Fernet
from tenant_auth.testing import TEST_JWT_SECRET
from tenant_db.testing import create_test_database, drop_test_database

from common_errors import UpstreamServiceError

from app.models.sign_in import ConnectionTest, DirectoryIdentity
from app.services.password_hasher import PasswordHasher
from app.core.settings import Settings
from app.main import create_app

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
PLATFORM_KEY = "platform-admin-key-for-tests"
INTERNAL_TOKEN = "internal-token-for-tests"
ADMIN_PASSWORD = "Str0ng!AdminPassword#2026"


class FakeDirectory:
    """Stands in for AD/LDAP: accepts any (email, password) pair registered here, with groups."""

    def __init__(self):
        self.accounts: dict[str, str] = {}
        self.groups: dict[str, set[str]] = {}
        self.test_ok = True
        self.tested: list[dict] = []

    async def authenticate(self, tenant_id, provider, email, password):
        if not password or self.accounts.get(email) != password:
            return None
        return DirectoryIdentity(f"cn={email}", frozenset(g.lower() for g in self.groups.get(email, ())))

    def test(self, values, provider, test_email=None, test_password=None):
        self.tested.append(dict(values))
        report = ConnectionTest()
        report.add(True, "Connected to the directory")
        report.add(self.test_ok, "Service account bind" if self.test_ok else "Service account bind failed")
        return report


class FakeOidc:
    def __init__(self):
        self.email = "sso.user@acme.com"
        self.test_ok = True

    async def authorization_url(self, tenant_id, provider, state, code_challenge):
        return f"https://idp.acme.com/authorize?state={state}&code_challenge={code_challenge}"

    async def fetch_user_email(self, tenant_id, provider, code, code_verifier):
        assert code_verifier
        return self.email

    async def test(self, conf):
        report = ConnectionTest()
        report.add(self.test_ok, "Identity provider answered" if self.test_ok else "Client credentials rejected")
        return report


class FakeConfig:
    """Tenant settings as the System gateway would serve them (per tenant, decrypted)."""

    def __init__(self):
        self.values: dict[str, dict[str, dict[str, str]]] = {}
        self.fail = False

    def set(self, tenant_id, category, values):
        self.values.setdefault(str(tenant_id), {})[category] = dict(values)

    async def get_category(self, tenant_id, category):
        if self.fail:
            raise UpstreamServiceError("settings unavailable")
        return dict(self.values.get(str(tenant_id), {}).get(category, {}))


class FakeSettingsWriter:
    """Applies sign-in saves like the gateway: blank secrets are kept, one method stays enabled."""

    def __init__(self, config: FakeConfig):
        self.config = config
        self.saves: list[tuple] = []

    async def save_signin(self, tenant_id, category, values, remove, actor_id, actor_email):
        self.saves.append((str(tenant_id), category, dict(values)))
        tenant = self.config.values.setdefault(str(tenant_id), {})
        current = tenant.setdefault(category, {})
        for key, value in values.items():
            if value == "" and key in ("bind_password", "client_secret"):
                continue
            current[key] = value
        if values.get("enabled") == "true":
            for other, conf in tenant.items():
                if other != category and other.startswith("auth_"):
                    conf["enabled"] = "false"


class FakeDns:
    """TXT records the tenant domain verification looks up."""

    def __init__(self):
        self.txt: dict[str, list[str]] = {}

    async def txt_records(self, name):
        return list(self.txt.get(name, []))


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
    writer = FakeSettingsWriter(config)
    dns = FakeDns()
    app = create_app(settings, redis=redis, overrides={
        "directory": directory, "oidc": oidc, "config": config, "settings_writer": writer, "dns": dns,
        "hasher": PasswordHasher(rounds=4)})
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://identity") as client:
            yield type("Env", (), {"client": client, "app": app, "redis": redis, "directory": directory,
                                   "oidc": oidc, "config": config, "writer": writer, "db": database,
                                   "dns": dns})


@pytest.fixture
async def client(env):
    return env.client


async def onboard(client, slug: str | None = None) -> dict:
    slug = slug or f"t{uuid.uuid4().hex[:10]}"
    resp = await client.post(
        "/api/v1/identity/tenants",
        headers={"X-Platform-Admin-Key": PLATFORM_KEY},
        json={"name": f"Tenant {slug}", "slug": slug, "admin_full_name": "Sarah Jenkins",
              "admin_email": f"admin@{slug}.com", "admin_password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def login(client, tenant_id: str, email: str, password: str, provider: str = "local") -> httpx.Response:
    return await client.post("/api/v1/identity/auth/login", headers={"X-Tenant-ID": tenant_id},
                             json={"email": email, "password": password, "provider": provider})


async def admin_headers(client, tenant: dict) -> dict:
    resp = await login(client, tenant["tenant_id"], f"admin@{tenant['slug']}.com", ADMIN_PASSWORD)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}", "X-Tenant-ID": tenant["tenant_id"]}
