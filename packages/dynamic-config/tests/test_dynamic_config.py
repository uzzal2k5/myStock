import uuid

import fakeredis.aioredis
import httpx
import pytest
from cryptography.fernet import Fernet

from common_errors import ConfigurationMissingError, UpstreamServiceError
from dynamic_config import DynamicConfigManager, SettingsCipher


async def test_http_loader_cache_and_decrypt(tmp_path):
    key = Fernet.generate_key().decode()
    cipher = SettingsCipher(key)
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["x-internal-token"] == "tok"
        return httpx.Response(200, json={"settings": {
            "password": {"value": cipher.encrypt("pw"), "is_secret": True},
            "dir": {"value": str(tmp_path / "files"), "is_secret": False}}})

    redis = fakeredis.aioredis.FakeRedis()
    mgr = DynamicConfigManager(redis, cipher, system_service_url="http://system", internal_token="tok",
                               http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    tid = uuid.uuid4()
    assert await mgr.get(tid, "smtp", "password") == "pw"
    assert await mgr.get(tid, "smtp", "password") == "pw"
    assert len(calls) == 1  # second read served from Redis
    cached = await redis.get(f"tenant:{tid}:settings:smtp")
    assert b"pw\"" not in cached  # secrets stay ciphertext in Redis
    path = await mgr.get_dynamic_directory(tid, "dir", category="smtp")
    assert path.exists()
    with pytest.raises(ConfigurationMissingError):
        await mgr.get(tid, "smtp", "missing", required=True)
    with pytest.raises(ConfigurationMissingError):
        await mgr.require_category(tid, "smtp", ["host"])
    await mgr.invalidate(tid, "smtp")
    assert await redis.get(f"tenant:{tid}:settings:smtp") is None


async def test_errors():
    with pytest.raises(ValueError):
        SettingsCipher("")
    with pytest.raises(ValueError):
        DynamicConfigManager(fakeredis.aioredis.FakeRedis(), SettingsCipher(Fernet.generate_key().decode()))
    mgr = DynamicConfigManager(fakeredis.aioredis.FakeRedis(), SettingsCipher(Fernet.generate_key().decode()),
                               system_service_url="http://system",
                               http_client=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503))))
    with pytest.raises(UpstreamServiceError):
        await mgr.get_category(uuid.uuid4(), "smtp")

    async def loader(t, c):
        return {"dir": {"value": "relative/path", "is_secret": False}}

    mgr = DynamicConfigManager(fakeredis.aioredis.FakeRedis(), SettingsCipher(Fernet.generate_key().decode()),
                               loader=loader)
    with pytest.raises(ConfigurationMissingError):
        await mgr.get_dynamic_directory(uuid.uuid4(), "dir")
