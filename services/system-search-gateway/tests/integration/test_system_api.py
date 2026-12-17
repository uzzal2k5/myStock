import uuid

import asyncpg
from dynamic_config import DynamicConfigManager, SettingsCipher

from app.services.global_search import SearchIndexer

from ..conftest import API, INTERNAL, KEY, headers_with


async def test_upsert_setting_busts_cache_and_masks_secret(client, env, tenant):
    """TC-FUNC-02: change a path at runtime; cache is invalidated immediately."""
    h, tid = tenant["headers"], tenant["tenant_id"]
    cache_key = f"tenant:{tid}:settings:storage_paths"
    await env.redis.set(cache_key, '{"email_attachments_dir": {"value": "/old", "is_secret": false}}')
    resp = await client.put(f"{API}/settings/storage_paths/email_attachments_dir", headers=h,
                            json={"config_value": "/mnt/saas_storage/acme/email_attachments", "is_secret": False})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["cache_invalidated"] is True and body["category"] == "storage_paths"
    assert await env.redis.get(cache_key) is None

    secret = await client.put(f"{API}/settings/smtp/password", headers=h,
                              json={"config_value": "SmtpP@ss!", "is_secret": True})
    assert secret.json()["config_value"] == "********"
    listing = (await client.get(f"{API}/settings", headers=h)).json()
    assert {(s["category"], s["config_key"]) for s in listing["items"]} == {
        ("smtp", "password"), ("storage_paths", "email_attachments_dir")}
    assert "SmtpP@ss!" not in str(listing) and "smtp" in listing["known_categories"]

    # update in place keeps a single row
    await client.put(f"{API}/settings/storage_paths/email_attachments_dir", headers=h,
                     json={"config_value": "/srv/acme/attachments"})
    only = (await client.get(f"{API}/settings?category=storage_paths", headers=h)).json()
    assert only["total"] == 1 and only["items"][0]["config_value"] == "/srv/acme/attachments"


async def test_secret_is_ciphertext_at_rest_and_in_internal_api(client, env, tenant):
    """TC-SEC-05 for tenant_settings + the DynamicConfigManager round trip used by other services."""
    h, tid = tenant["headers"], tenant["tenant_id"]
    await client.put(f"{API}/settings/smtp/password", headers=h, json={"config_value": "TopSecret#1", "is_secret": True})
    await client.put(f"{API}/settings/smtp/host", headers=h, json={"config_value": "smtp.acme.com"})
    conn = await asyncpg.connect(env.db.app_dsn)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.current_tenant', $1, true)", str(tid))
            raw = await conn.fetchval("SELECT config_value FROM tenant_settings WHERE config_key='password'")
        assert raw != "TopSecret#1" and "TopSecret" not in raw
    finally:
        await conn.close()

    internal = await client.get("/internal/v1/settings/smtp", headers={"X-Internal-Token": INTERNAL,
                                                                       "X-Tenant-ID": str(tid)})
    payload = internal.json()["settings"]
    assert payload["host"]["value"] == "smtp.acme.com" and payload["password"]["is_secret"] is True
    assert "TopSecret" not in payload["password"]["value"]
    assert (await client.get("/internal/v1/settings/smtp", headers={"X-Tenant-ID": str(tid)})).status_code == 401

    async def loader(tenant_id, category):
        return payload

    mgr = DynamicConfigManager(env.redis, SettingsCipher(KEY), loader=loader)
    values = await mgr.get_category(uuid.uuid4(), "smtp")
    assert values == {"host": "smtp.acme.com", "password": "TopSecret#1"}


async def test_setting_validation(client, tenant):
    h = tenant["headers"]
    cases = [
        ("storage_paths", "dir", {"config_value": "relative/path"}),
        ("storage_paths", "dir", {"config_value": "/mnt/../etc"}),
        ("alerts", "api_key", {"config_value": "plain", "is_secret": False}),
        ("smtp", "port", {"config_value": "99999"}),
        ("smtp", "hostname", {"config_value": "typo-key"}),
        ("auth_ldap", "server_uri", {"config_value": "https://not-ldap.acme.com"}),
        ("auth_sso", "azure", {"config_value": "missing field"}),
        ("urls", "portal_url", {"config_value": "javascript:alert(1)"}),
        ("BAD CAT", "x", {"config_value": "v"}),
    ]
    for cat, key, body in cases:
        resp = await client.put(f"{API}/settings/{cat}/{key}", headers=h, json=body)
        assert resp.status_code in (400, 422), (cat, key, resp.text)
    ok = await client.put(f"{API}/settings/auth_sso/azure.token_endpoint", headers=h,
                          json={"config_value": "https://login.microsoftonline.com/x/oauth2/v2.0/token"})
    assert ok.status_code == 200
    assert (await client.delete(f"{API}/settings/auth_sso/azure.token_endpoint", headers=h)).status_code == 204
    assert (await client.delete(f"{API}/settings/auth_sso/azure.token_endpoint", headers=h)).status_code == 404


async def test_settings_rbac_and_isolation(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    await client.put(f"{API}/settings/urls/portal_url", headers=h, json={"config_value": "https://it.acme.com"})
    reader = await headers_with(env, tid, ["settings:read"])
    assert (await client.put(f"{API}/settings/urls/portal_url", headers=reader,
                             json={"config_value": "https://evil.com"})).status_code == 403
    other = await headers_with(env, uuid.uuid4(), ["settings:read"])
    assert (await client.get(f"{API}/settings", headers=other)).json()["total"] == 0


async def test_search_is_tenant_scoped(client, env, tenant):
    """TC-SEC-07 + TC-FUNC-09."""
    h, tid = tenant["headers"], tenant["tenant_id"]
    indexer = SearchIndexer(env.index)
    other_tenant = uuid.uuid4()
    await indexer.handle(str(tid), {"module": "domains_certificates", "record_id": "dd44", "action": "upsert",
                                    "title": "*.acme.com (SSL/TLS)", "highlight": "Expires 2027-01-05 • DigiCert Inc.",
                                    "text": "acme.com DigiCert"})
    await indexer.handle(str(tid), {"module": "virtual_machines", "record_id": "aa11", "action": "upsert",
                                    "title": "prod-db-node-01.acme.internal", "highlight": "10.24.10.15",
                                    "text": "prod-db-node-01.acme.internal 10.24.10.15"})
    await indexer.handle(str(other_tenant), {"module": "virtual_machines", "record_id": "zz", "action": "upsert",
                                             "title": "acme.com secret box", "text": "acme.com"})
    await indexer.handle(str(tid), {"module": "unknown", "record_id": "x", "title": "acme.com"})  # ignored

    resp = (await client.get(f"{API}/search", params={"q": "acme"}, headers=h)).json()
    assert resp["total_hits"] == 2 and {r["record_id"] for r in resp["results"]} == {"dd44", "aa11"}
    only_vms = (await client.get(f"{API}/search", params={"q": "acme", "modules": "virtual_machines"},
                                 headers=h)).json()
    assert [r["record_id"] for r in only_vms["results"]] == ["aa11"]
    bad = await client.get(f"{API}/search", params={"q": "acme", "modules": "users"}, headers=h)
    assert bad.status_code == 400
    await indexer.handle(str(tid), {"module": "virtual_machines", "record_id": "aa11", "action": "delete"})
    assert (await client.get(f"{API}/search", params={"q": "acme"}, headers=h)).json()["total_hits"] == 1
    no_perm = await headers_with(env, tid, ["settings:read"])
    assert (await client.get(f"{API}/search", params={"q": "acme"}, headers=no_perm)).status_code == 403
