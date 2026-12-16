import uuid

import asyncpg
import pytest

from ..conftest import API, headers_with

CRED = {"title": "ESXi Cluster 02 Root Access", "target_url": "https://10.24.0.10/ui", "username": "root",
        "password": "V3ry$ecretHyp3rvisorPass!", "linked_asset_type": "hardware",
        "linked_asset_id": "bb222222-cc33-dd44-ee55-ff6666666666"}


async def test_store_mask_reveal_audit(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    resp = await client.post(f"{API}/credentials", headers=h, json=CRED)
    assert resp.status_code == 201
    cred = resp.json()
    assert cred["password_masked"] == "********" and "password" not in cred and cred["encryption_key_id"] == "k2"
    assert int(await env.redis.get(f"tenant:{tid}:counts:credentials")) == 1

    listing = (await client.get(f"{API}/credentials", headers=h)).json()
    assert listing["total"] == 1 and "V3ry" not in str(listing)
    assert "V3ry" not in (await client.get(f"{API}/credentials/{cred['vault_id']}", headers=h)).text

    no_reason = await client.post(f"{API}/credentials/{cred['vault_id']}/reveal", headers=h, json={"reason": "x"})
    assert no_reason.status_code == 422
    rev = await client.post(f"{API}/credentials/{cred['vault_id']}/reveal",
                            headers={**h, "X-Forwarded-For": "203.0.113.9", "User-Agent": "pytest"},
                            json={"reason": "Emergency storage host maintenance under Ticket #INC-402"})
    assert rev.status_code == 200 and rev.headers["cache-control"] == "no-store"
    body = rev.json()
    assert body["password"] == CRED["password"] and body["clipboard_ttl_seconds"] == 30

    logs = (await client.get(f"{API}/audit-logs?action=reveal", headers=h)).json()
    assert logs["total"] == 1
    entry = logs["items"][0]
    assert entry["audit_event_id"] == body["audit_event_id"] and entry["ip_address"] == "203.0.113.9"
    assert entry["reason"].startswith("Emergency")
    events = await env.redis.xrange("events:credential.revealed")
    assert any(e[1][b"tenant_id"] == str(tid).encode() for e in events)


async def test_ciphertext_at_rest_and_audit_immutable(client, env, tenant):
    """TC-SEC-05: raw rows hold ciphertext only; audit rows cannot be altered."""
    h, tid = tenant["headers"], tenant["tenant_id"]
    cred = (await client.post(f"{API}/credentials", headers=h, json=CRED)).json()
    conn = await asyncpg.connect(env.db.app_dsn)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.current_tenant', $1, true)", str(tid))
            row = await conn.fetchrow("SELECT * FROM credential_vault WHERE vault_id=$1", uuid.UUID(cred["vault_id"]))
            assert CRED["password"] not in str(dict(row))
        with pytest.raises(asyncpg.exceptions.RaiseError):
            async with conn.transaction():
                await conn.execute("SELECT set_config('app.current_tenant', $1, true)", str(tid))
                await conn.execute("DELETE FROM vault_audit_logs")
    finally:
        await conn.close()


async def test_rotate_update_delete(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    cred = (await client.post(f"{API}/credentials", headers=h, json=CRED)).json()
    vid = cred["vault_id"]
    await client.patch(f"{API}/credentials/{vid}", headers=h, json={"password": "N3w!RotatedSecret"})
    await client.patch(f"{API}/credentials/{vid}", headers=h, json={"title": "Renamed"})
    rev = await client.post(f"{API}/credentials/{vid}/reveal", headers=h, json={"reason": "verify rotation"})
    assert rev.json()["password"] == "N3w!RotatedSecret"
    assert (await client.delete(f"{API}/credentials/{vid}", headers=h)).status_code == 204
    assert (await client.get(f"{API}/credentials/{vid}", headers=h)).status_code == 404
    actions = [e["action"] for e in (await client.get(f"{API}/audit-logs?vault_id={vid}", headers=h)).json()["items"]]
    assert actions == ["delete", "reveal", "update", "rotate", "create"]
    assert int(await env.redis.get(f"tenant:{tid}:counts:credentials")) == 0
    assert (await client.patch(f"{API}/credentials/{uuid.uuid4()}", headers=h, json={"title": "x"})).status_code == 404


async def test_rbac_reveal_requires_permission(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    cred = (await client.post(f"{API}/credentials", headers=h, json=CRED)).json()
    reader = await headers_with(env, tid, ["vault:read"])
    assert (await client.get(f"{API}/credentials", headers=reader)).status_code == 200
    denied = await client.post(f"{API}/credentials/{cred['vault_id']}/reveal", headers=reader,
                               json={"reason": "curious reader"})
    assert denied.status_code == 403 and "vault:reveal" in denied.json()["detail"]
    assert (await client.get(f"{API}/audit-logs", headers=reader)).status_code == 403
    assert (await client.delete(f"{API}/credentials/{cred['vault_id']}", headers=reader)).status_code == 403


async def test_cross_tenant_reveal_is_404(client, env, tenant):
    cred = (await client.post(f"{API}/credentials", headers=tenant["headers"], json=CRED)).json()
    other = await headers_with(env, uuid.uuid4(), ["vault:read", "vault:reveal"])
    r = await client.post(f"{API}/credentials/{cred['vault_id']}/reveal", headers=other, json={"reason": "steal it"})
    assert r.status_code == 404


async def test_reveal_rate_limit(client, env, tenant):
    h = tenant["headers"]
    cred = (await client.post(f"{API}/credentials", headers=h, json=CRED)).json()
    codes = [(await client.post(f"{API}/credentials/{cred['vault_id']}/reveal", headers=h,
                                json={"reason": "rate limit test"})).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
