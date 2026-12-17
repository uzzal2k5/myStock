import uuid

import asyncpg
import pytest

from ..conftest import ADMIN_PASSWORD, INTERNAL_TOKEN, PLATFORM_KEY, admin_headers, login, onboard

API = "/api/v1/identity"


async def test_onboarding_requires_superadmin(client):
    resp = await client.post(f"{API}/tenants", json={"name": "x", "slug": "x", "admin_full_name": "x",
                                                     "admin_email": "a@acme.com", "admin_password": ADMIN_PASSWORD})
    assert resp.status_code == 403
    assert resp.json()["error_code"] == "PERMISSION_DENIED"


async def test_onboard_and_duplicate_tenant_id(client):
    tenant = await onboard(client)
    assert tenant["status"] == "active" and tenant["admin_user_id"]
    resp = await client.post(f"{API}/tenants", headers={"X-Platform-Admin-Key": PLATFORM_KEY},
                             json={"name": "Dup", "slug": tenant["slug"], "admin_full_name": "x",
                                   "admin_email": "a@acme.com", "admin_password": ADMIN_PASSWORD})
    assert resp.status_code == 409


async def test_weak_admin_password_rejected(client):
    resp = await client.post(f"{API}/tenants", headers={"X-Platform-Admin-Key": PLATFORM_KEY},
                             json={"name": "Weak", "slug": "weakpw", "admin_full_name": "x",
                                   "admin_email": "a@acme.com", "admin_password": "alllowercaseletters"})
    assert resp.status_code == 400


async def test_local_login_issues_jwt_with_claims(client, env):
    tenant = await onboard(client)
    resp = await login(client, tenant["tenant_id"], f"admin@{tenant['slug']}.com", ADMIN_PASSWORD)
    assert resp.status_code == 200
    body = resp.json()
    assert body["token_type"] == "bearer" and body["expires_in"] == 3600
    assert body["user"]["role"] == "Tenant Administrator"
    ctx = env.app.state.tenant_auth.tokens.decode(body["access_token"])
    assert str(ctx.tenant_id) == tenant["tenant_id"] and "vault:reveal" in ctx.permissions


async def test_bad_password_and_unknown_user_return_401(client):
    tenant = await onboard(client)
    assert (await login(client, tenant["tenant_id"], f"admin@{tenant['slug']}.com", "nope")).status_code == 401
    assert (await login(client, tenant["tenant_id"], "ghost@acme.com", "nope")).status_code == 401
    assert (await login(client, str(uuid.uuid4()), "ghost@acme.com", "nope")).status_code == 401


async def test_cross_tenant_header_spoofing_blocked(client):
    a, b = await onboard(client), await onboard(client)
    headers = await admin_headers(client, a)
    spoof = {**headers, "X-Tenant-ID": b["tenant_id"]}
    resp = await client.get(f"{API}/users", headers=spoof)
    assert resp.status_code == 403 and resp.json()["error_code"] == "TENANT_MISMATCH"
    resp = await client.get(f"{API}/users", headers={"Authorization": headers["Authorization"]})
    assert resp.status_code == 403


async def test_user_crud_rbac_and_revocation(client):
    tenant = await onboard(client)
    headers = await admin_headers(client, tenant)
    roles = (await client.get(f"{API}/roles", headers=headers)).json()
    read_only = next(r for r in roles["items"] if r["name"] == "Tenant User")

    resp = await client.post(f"{API}/users", headers=headers, json={
        "email": "contractor.alex@vendor.com", "full_name": "Alex Rivera", "auth_provider": "local",
        "password": "TempContractor#2026!", "role_id": read_only["role_id"], "is_active": True})
    assert resp.status_code == 201, resp.text
    alex = resp.json()
    assert alex["tenant_id"] == tenant["tenant_id"] and "password" not in alex

    # duplicate
    dup = await client.post(f"{API}/users", headers=headers, json={
        "email": "contractor.alex@vendor.com", "auth_provider": "local", "password": "TempContractor#2026!"})
    assert dup.status_code == 409

    # read-only user cannot write (TC-SEC-02)
    tok = (await login(client, tenant["tenant_id"], "contractor.alex@vendor.com", "TempContractor#2026!")).json()
    alex_headers = {"Authorization": f"Bearer {tok['access_token']}", "X-Tenant-ID": tenant["tenant_id"]}
    assert (await client.get(f"{API}/users", headers=alex_headers)).status_code == 200
    denied = await client.post(f"{API}/roles", headers=alex_headers, json={"name": "Hax", "permissions": {}})
    assert denied.status_code == 403 and "roles:write" in denied.json()["detail"]

    # deactivate -> previously issued token rejected immediately (TC-SEC-03)
    resp = await client.patch(f"{API}/users/{alex['user_id']}", headers=headers, json={"is_active": False})
    assert resp.status_code == 200 and resp.json()["is_active"] is False
    replay = await client.get(f"{API}/users", headers=alex_headers)
    assert replay.status_code == 401 and replay.json()["error_code"] == "TOKEN_REVOKED"
    # and the refresh token no longer works
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": tok["refresh_token"]})).status_code == 401

    # filters + single get
    listing = (await client.get(f"{API}/users?is_active=false&q=alex", headers=headers)).json()
    assert listing["total"] == 1
    assert (await client.get(f"{API}/users/{alex['user_id']}", headers=headers)).status_code == 200
    assert (await client.get(f"{API}/users/{uuid.uuid4()}", headers=headers)).status_code == 404


async def test_cannot_deactivate_self_and_federated_password_rules(client):
    tenant = await onboard(client)
    headers = await admin_headers(client, tenant)
    resp = await client.patch(f"{API}/users/{tenant['admin_user_id']}", headers=headers, json={"is_active": False})
    assert resp.status_code == 400
    resp = await client.post(f"{API}/users", headers=headers, json={
        "email": "ad.user@acme.com", "auth_provider": "ad", "password": "Whatever#12345"})
    assert resp.status_code == 400
    resp = await client.post(f"{API}/users", headers=headers, json={"email": "nopw@acme.com", "auth_provider": "local"})
    assert resp.status_code == 400


async def test_roles_create_update_and_validation(client):
    tenant = await onboard(client)
    headers = await admin_headers(client, tenant)
    payload = {"name": "Helpdesk_Technician", "permissions": {
        "vm": ["read"], "hardware": ["read", "write"], "license": ["read"], "tasks": ["read", "write"], "vault": []}}
    resp = await client.post(f"{API}/roles", headers=headers, json=payload)
    assert resp.status_code == 201
    role = resp.json()
    assert role["permissions"]["hardware"] == ["read", "write"]
    assert (await client.post(f"{API}/roles", headers=headers, json=payload)).status_code == 409
    bad = await client.post(f"{API}/roles", headers=headers, json={"name": "Bad", "permissions": {"vm": ["fly"]}})
    assert bad.status_code == 400
    upd = await client.patch(f"{API}/roles/{role['role_id']}", headers=headers,
                             json={"permissions": {"vm": ["read", "write"]}})
    assert upd.status_code == 200 and upd.json()["permissions"] == {"vm": ["read", "write"]}
    roles = (await client.get(f"{API}/roles", headers=headers)).json()["items"]
    system = next(r for r in roles if r["name"] == "Tenant Administrator")
    assert (await client.patch(f"{API}/roles/{system['role_id']}", headers=headers,
                               json={"name": "Hacked"})).status_code == 400


async def test_role_change_revokes_tokens(client):
    tenant = await onboard(client)
    headers = await admin_headers(client, tenant)
    role = (await client.post(f"{API}/roles", headers=headers,
                              json={"name": "Ops", "permissions": {"users": ["read"]}})).json()
    await client.post(f"{API}/users", headers=headers, json={
        "email": "ops@acme.com", "auth_provider": "local", "password": "OpsPassword#2026", "role_id": role["role_id"]})
    tok = (await login(client, tenant["tenant_id"], "ops@acme.com", "OpsPassword#2026")).json()
    ops = {"Authorization": f"Bearer {tok['access_token']}", "X-Tenant-ID": tenant["tenant_id"]}
    assert (await client.get(f"{API}/users", headers=ops)).status_code == 200
    await client.patch(f"{API}/roles/{role['role_id']}", headers=headers, json={"permissions": {"roles": ["read"]}})
    assert (await client.get(f"{API}/users", headers=ops)).status_code == 401


async def test_refresh_rotates_tokens(client):
    tenant = await onboard(client)
    tok = (await login(client, tenant["tenant_id"], f"admin@{tenant['slug']}.com", ADMIN_PASSWORD)).json()
    first = await client.post(f"{API}/auth/refresh", json={"refresh_token": tok["refresh_token"]})
    assert first.status_code == 200 and first.json()["refresh_token"] != tok["refresh_token"]
    again = await client.post(f"{API}/auth/refresh", json={"refresh_token": tok["refresh_token"]})
    assert again.status_code == 401


async def test_directory_login_needs_an_account_or_group_rules(client, env):
    tenant = await onboard(client)
    headers = await admin_headers(client, tenant)
    await client.post(f"{API}/users", headers=headers, json={"email": "j.doe@acme.com", "auth_provider": "ad"})
    env.directory.accounts["j.doe@acme.com"] = "CorpDirectoryPassword!99"
    env.config.set(tenant["tenant_id"], "auth_ad", {"enabled": "true"})
    ok = await login(client, tenant["tenant_id"], "j.doe@acme.com", "CorpDirectoryPassword!99", "ad")
    assert ok.status_code == 200
    # LDAP is not the enabled method
    assert (await login(client, tenant["tenant_id"], "j.doe@acme.com", "CorpDirectoryPassword!99",
                        "ldap")).status_code == 401
    # unknown directory user with no group rules -> 401 (no automatic account), with group rules -> created
    env.directory.accounts["new.hire@acme.com"] = "DirPass!2026x"
    env.config.set(tenant["tenant_id"], "auth_ad", {})
    env.config.set(tenant["tenant_id"], "auth_ldap", {"enabled": "true"})
    assert (await login(client, tenant["tenant_id"], "new.hire@acme.com", "DirPass!2026x", "ldap")).status_code == 401
    # an AD account can't sign in through LDAP
    assert (await login(client, tenant["tenant_id"], "j.doe@acme.com", "CorpDirectoryPassword!99",
                        "ldap")).status_code == 401
    # the removed "create users on first sign-in" setting no longer does anything
    roles = (await client.get(f"{API}/roles", headers=headers)).json()["items"]
    ro = next(r for r in roles if r["name"] == "Tenant User")
    env.config.set(tenant["tenant_id"], "auth_ldap",
                   {"enabled": "true", "jit_provision": "true", "default_role_id": ro["role_id"]})
    assert (await login(client, tenant["tenant_id"], "new.hire@acme.com", "DirPass!2026x", "ldap")).status_code == 401
    env.config.set(tenant["tenant_id"], "auth_ldap", {"enabled": "true", "allowed_group_cn": "staff"})
    env.directory.groups["new.hire@acme.com"] = {"staff"}
    resp = await login(client, tenant["tenant_id"], "new.hire@acme.com", "DirPass!2026x", "ldap")
    assert resp.status_code == 200 and resp.json()["user"]["role"] == "Tenant User"


async def test_sso_flow(client, env):
    tenant = await onboard(client)
    headers = await admin_headers(client, tenant)
    await client.post(f"{API}/users", headers=headers, json={"email": "sso.user@acme.com", "auth_provider": "sso"})
    resp = await client.get(f"{API}/auth/sso/azure/authorize", params={"tenant_id": tenant["tenant_id"]})
    assert resp.status_code == 307
    state = resp.headers["location"].split("state=")[1].split("&")[0]
    done = await client.post(f"{API}/auth/sso/azure/callback", json={"code": "abc", "state": state})
    assert done.status_code == 200 and done.json()["user"]["email"] == "sso.user@acme.com"
    replay = await client.post(f"{API}/auth/sso/azure/callback", json={"code": "abc", "state": state})
    assert replay.status_code == 401
    saml = await client.get(f"{API}/auth/sso/saml/authorize", params={"tenant_id": tenant["tenant_id"]})
    assert saml.status_code == 501


async def test_internal_endpoints_require_service_token(client):
    tenant = await onboard(client)
    assert (await client.get("/internal/v1/tenants/active")).status_code == 401
    resp = await client.get("/internal/v1/tenants/active", headers={"X-Internal-Token": INTERNAL_TOKEN})
    assert any(t["tenant_id"] == tenant["tenant_id"] for t in resp.json())
    user = await client.get(f"/internal/v1/users/{tenant['admin_user_id']}",
                            headers={"X-Internal-Token": INTERNAL_TOKEN, "X-Tenant-ID": tenant["tenant_id"]})
    assert user.status_code == 200 and user.json()["email"].startswith("admin@")
    people = await client.get("/internal/v1/users", params={"q": "admin"},
                              headers={"X-Internal-Token": INTERNAL_TOKEN, "X-Tenant-ID": tenant["tenant_id"]})
    assert people.status_code == 200 and [p["user_id"] for p in people.json()] == [tenant["admin_user_id"]]


async def test_rls_blocks_rows_without_or_with_other_tenant(client, env):
    """TC-SEC-01 at the database layer: RLS returns 0 rows across tenants."""
    a, b = await onboard(client), await onboard(client)
    conn = await asyncpg.connect(env.db.app_dsn)
    try:
        assert await conn.fetchval("SELECT count(*) FROM users") == 0  # no tenant set
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.current_tenant', $1, true)", a["tenant_id"])
            rows = await conn.fetch("SELECT tenant_id FROM users")
            assert rows and all(str(r["tenant_id"]) == a["tenant_id"] for r in rows)
            n = await conn.fetchval("SELECT count(*) FROM users WHERE tenant_id = $1", uuid.UUID(b["tenant_id"]))
            assert n == 0
            with pytest.raises(asyncpg.exceptions.InsufficientPrivilegeError):
                await conn.execute(
                    "INSERT INTO roles(role_id, tenant_id, name, permissions) VALUES ($1, $2, 'x', '{}')",
                    uuid.uuid4(), uuid.UUID(b["tenant_id"]))
    finally:
        await conn.close()


async def test_health(client):
    assert (await client.get("/health/live")).json() == {"status": "ok"}
    assert (await client.get("/health/ready")).status_code == 200
    assert (await client.get("/metrics")).status_code == 200
