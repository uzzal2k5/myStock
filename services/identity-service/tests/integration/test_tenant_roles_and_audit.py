"""Human-readable Tenant ID, Tenant Administrator / Tenant User roles and the admin audit log."""

import shutil
import tempfile
import uuid
from pathlib import Path

import asyncpg
from tenant_db.migrate import apply_migrations
from tenant_db.testing import create_test_database, drop_test_database

from ..conftest import ADMIN_PASSWORD, MIGRATIONS, PLATFORM_KEY, admin_headers, login, onboard

API = "/api/v1/identity"


def _bearer(tok: dict, tenant: str) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}", "X-Tenant-ID": tenant}


async def _make_user(client, headers, email, password="UserPassword#2026", **extra):
    resp = await client.post(f"{API}/users", headers=headers, json={
        "email": email, "auth_provider": "local", "password": password, **extra})
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_login_with_plain_text_tenant_id(client, env):
    tenant = await onboard(client, f"acme-{uuid.uuid4().hex[:6]}")
    email = f"admin@{tenant['slug']}.com"
    # Tenant ID in the body, any case
    resp = await client.post(f"{API}/auth/login", json={"tenant": tenant["slug"].upper(), "email": email,
                                                       "password": ADMIN_PASSWORD})
    assert resp.status_code == 200, resp.text
    user = resp.json()["user"]
    assert user["tenant"] == tenant["slug"] and user["tenant_name"] == f"Tenant {tenant['slug']}"
    assert user["tenant_role"] == "tenant_admin"
    ctx = env.app.state.tenant_auth.tokens.decode(resp.json()["access_token"])
    assert ctx.tenant_slug == tenant["slug"] and ctx.is_tenant_admin
    # Tenant ID in the header (old clients) and the slug accepted as X-Tenant-ID afterwards
    resp = await login(client, tenant["slug"], email, ADMIN_PASSWORD)
    assert resp.status_code == 200
    assert (await client.get(f"{API}/users", headers=_bearer(resp.json(), tenant["slug"]))).status_code == 200
    # unknown Tenant ID / none at all
    assert (await login(client, "no-such-tenant", email, ADMIN_PASSWORD)).status_code == 401
    missing = await client.post(f"{API}/auth/login", json={"email": email, "password": ADMIN_PASSWORD})
    assert missing.status_code == 400


async def test_onboarding_derives_tenant_id_from_name(client):
    name = f"Globex Corp {uuid.uuid4().hex[:4]}"
    resp = await client.post(f"{API}/tenants", headers={"X-Platform-Admin-Key": PLATFORM_KEY}, json={
        "name": name, "admin_full_name": "x", "admin_email": "a@globex.com", "admin_password": ADMIN_PASSWORD})
    assert resp.status_code == 201, resp.text
    assert resp.json()["slug"] == name.lower().replace(" ", "-")
    # legacy "subdomain" field still works
    legacy = f"legacy{uuid.uuid4().hex[:6]}"
    resp = await client.post(f"{API}/tenants", headers={"X-Platform-Admin-Key": PLATFORM_KEY}, json={
        "name": "Legacy", "subdomain": legacy, "admin_full_name": "x", "admin_email": "a@l.com",
        "admin_password": ADMIN_PASSWORD})
    assert resp.status_code == 201 and resp.json()["slug"] == legacy
    reserved = await client.post(f"{API}/tenants", headers={"X-Platform-Admin-Key": PLATFORM_KEY}, json={
        "name": "Admin", "admin_full_name": "x", "admin_email": "a@a.com", "admin_password": ADMIN_PASSWORD})
    assert reserved.status_code == 400


async def test_tenant_user_has_no_admin_rights(client, env):
    tenant = await onboard(client)
    admin = await admin_headers(client, tenant)
    roles = (await client.get(f"{API}/roles", headers=admin)).json()["items"]
    assert {r["name"] for r in roles} >= {"Tenant Administrator", "Tenant User"}
    helpdesk = (await client.post(f"{API}/roles", headers=admin, json={
        "name": "Helpdesk", "permissions": {"users": ["read", "write"]}})).json()
    # a role can never grant tenant:admin
    bad = await client.post(f"{API}/roles", headers=admin, json={"name": "Sneaky", "permissions": {"tenant": ["admin"]}})
    assert bad.status_code == 400

    u = await _make_user(client, admin, "helpdesk@acme.com", role_id=helpdesk["role_id"])
    assert u["tenant_role"] == "tenant_user"
    tok = (await login(client, tenant["tenant_id"], "helpdesk@acme.com", "UserPassword#2026")).json()
    assert tok["user"]["tenant_role"] == "tenant_user"
    hd = _bearer(tok, tenant["tenant_id"])
    ctx = env.app.state.tenant_auth.tokens.decode(tok["access_token"])
    assert not ctx.is_tenant_admin and "users:write" in ctx.permissions

    # users:write lets them manage Tenant Users (only Tenant Administrators add users) ...
    other = await _make_user(client, admin, "other@acme.com")
    assert (await client.post(f"{API}/users", headers=hd, json={
        "email": "new@acme.com", "auth_provider": "local", "password": "UserPassword#2026"})).status_code == 403
    assert (await client.patch(f"{API}/users/{other['user_id']}", headers=hd,
                               json={"full_name": "Other"})).status_code == 200
    # ... but not create admins, promote anyone, or touch an admin account
    denied = await client.post(f"{API}/users", headers=hd, json={
        "email": "evil@acme.com", "auth_provider": "local", "password": "UserPassword#2026",
        "tenant_role": "tenant_admin"})
    assert denied.status_code == 403
    assert (await client.patch(f"{API}/users/{u['user_id']}", headers=hd,
                               json={"tenant_role": "tenant_admin"})).status_code == 403
    assert (await client.patch(f"{API}/users/{tenant['admin_user_id']}", headers=hd,
                               json={"password": "Taken0ver#2026!"})).status_code == 403
    # admin-only endpoints
    assert (await client.get(f"{API}/audit", headers=hd)).status_code == 403
    assert (await client.patch(f"{API}/tenant", headers=hd, json={"name": "Pwned"})).status_code == 403
    assert (await client.get(f"{API}/tenant", headers=hd)).json()["tenant"] == tenant["slug"]


async def test_promote_demote_and_last_admin_guard(client, env):
    tenant = await onboard(client)
    admin = await admin_headers(client, tenant)
    bob = await _make_user(client, admin, "bob@acme.com")
    bob_tok = (await login(client, tenant["tenant_id"], "bob@acme.com", "UserPassword#2026")).json()
    bob_h = _bearer(bob_tok, tenant["tenant_id"])

    # promote: Bob's old token is revoked; a new login carries tenant:admin
    resp = await client.patch(f"{API}/users/{bob['user_id']}", headers=admin, json={"tenant_role": "tenant_admin"})
    assert resp.status_code == 200 and resp.json()["tenant_role"] == "tenant_admin"
    assert (await client.get(f"{API}/tenant", headers=bob_h)).status_code == 401
    bob_tok = (await login(client, tenant["tenant_id"], "bob@acme.com", "UserPassword#2026")).json()
    bob_h = _bearer(bob_tok, tenant["tenant_id"])
    assert (await client.get(f"{API}/audit", headers=bob_h)).status_code == 200
    listing = (await client.get(f"{API}/users?tenant_role=tenant_admin", headers=admin)).json()
    assert listing["total"] == 2

    # Bob demotes the original admin; then the last admin (Bob) cannot demote or be deactivated
    resp = await client.patch(f"{API}/users/{tenant['admin_user_id']}", headers=bob_h,
                              json={"tenant_role": "tenant_user"})
    assert resp.status_code == 200
    last = await client.patch(f"{API}/users/{bob['user_id']}", headers=bob_h, json={"tenant_role": "tenant_user"})
    assert last.status_code == 400 and "at least one" in last.json()["detail"]


async def test_audit_log_records_admin_changes(client):
    tenant = await onboard(client)
    admin = await admin_headers(client, tenant)
    u = await _make_user(client, admin, "carol@acme.com")
    await client.patch(f"{API}/users/{u['user_id']}", headers=admin, json={"tenant_role": "tenant_admin"})
    await client.patch(f"{API}/users/{u['user_id']}", headers=admin, json={"password": "NewPassword#2026!"})
    role = (await client.post(f"{API}/roles", headers=admin, json={"name": "Ops", "permissions": {"vm": ["read"]}})).json()
    await client.patch(f"{API}/roles/{role['role_id']}", headers=admin, json={"permissions": {"vm": ["read", "write"]}})
    renamed = await client.patch(f"{API}/tenant", headers=admin, json={"name": "Acme Renamed"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Acme Renamed"
    assert renamed.json()["tenant"] == tenant["slug"]  # the Tenant ID itself never changes

    log = (await client.get(f"{API}/audit?limit=50", headers=admin)).json()
    actions = [e["action"] for e in log["items"]]
    for expected in ("tenant.created", "user.created", "user.tenant_role_changed", "user.updated",
                     "role.created", "role.updated", "tenant.renamed"):
        assert expected in actions, expected
    pw = next(e for e in log["items"] if e["action"] == "user.updated")
    assert pw["details"]["changes"]["password"] == "reset" and "NewPassword" not in str(pw)
    promo = next(e for e in log["items"] if e["action"] == "user.tenant_role_changed")
    assert promo["actor_email"] == f"admin@{tenant['slug']}.com"
    assert promo["details"]["changes"]["tenant_role"] == {"from": "tenant_user", "to": "tenant_admin"}
    only_roles = (await client.get(f"{API}/audit?target_type=role", headers=admin)).json()
    assert {e["target_type"] for e in only_roles["items"]} == {"role"}

    # another tenant's admin sees none of it
    other = await onboard(client)
    theirs = (await client.get(f"{API}/audit", headers=await admin_headers(client, other))).json()
    assert all(e["target_id"] != u["user_id"] for e in theirs["items"])
    assert [e["action"] for e in theirs["items"]] == ["tenant.created"]


async def test_sso_authorize_accepts_tenant_id(client):
    tenant = await onboard(client)
    resp = await client.get(f"{API}/auth/sso/azure/authorize", params={"tenant": tenant["slug"]})
    assert resp.status_code == 307
    assert (await client.get(f"{API}/auth/sso/azure/authorize", params={"tenant": "nope"})).status_code == 401
    assert (await client.get(f"{API}/auth/sso/azure/authorize")).status_code == 400


async def test_migration_backfills_existing_tenants(tmp_path):
    """Existing data: subdomain becomes the Tenant ID and the old admin role's holders become admins."""
    first_only = Path(tempfile.mkdtemp(dir=tmp_path))
    shutil.copy(MIGRATIONS / "001_create_identity_tables.sql", first_only)
    db = await create_test_database("idmig", str(first_only))
    try:
        tid, admin_role, ro_role, admin_id, user_id = (uuid.uuid4() for _ in range(5))
        conn = await asyncpg.connect(db.app_dsn)
        try:
            await conn.execute("INSERT INTO tenants(tenant_id, name, subdomain) VALUES ($1, 'Old Co', 'oldco')", tid)
            async with conn.transaction():
                await conn.execute("SELECT set_config('app.current_tenant', $1, true)", str(tid))
                await conn.execute("INSERT INTO roles(role_id, tenant_id, name, is_system) VALUES "
                                   "($1, $3, 'Tenant_Admin', true), ($2, $3, 'Read_Only', true)",
                                   admin_role, ro_role, tid)
                await conn.execute("INSERT INTO users(user_id, tenant_id, email, auth_provider, role_id) VALUES "
                                   "($1, $3, 'boss@old.co', 'local', $4), ($2, $3, 'staff@old.co', 'local', $5)",
                                   admin_id, user_id, tid, admin_role, ro_role)
        finally:
            await conn.close()

        shutil.copy(MIGRATIONS / "002_tenant_slug_roles_audit.sql", first_only)
        await apply_migrations(db.app_dsn, str(first_only))

        conn = await asyncpg.connect(db.app_dsn)
        try:
            assert await conn.fetchval("SELECT slug FROM tenants WHERE tenant_id = $1", tid) == "oldco"
            async with conn.transaction():
                await conn.execute("SELECT set_config('app.current_tenant', $1, true)", str(tid))
                roles = dict(await conn.fetch("SELECT email, tenant_role FROM users"))
                names = {r["name"] for r in await conn.fetch("SELECT name FROM roles")}
            assert roles == {"boss@old.co": "tenant_admin", "staff@old.co": "tenant_user"}
            assert names == {"Tenant Administrator", "Tenant User"}
            # RLS is enforced again after the backfill
            assert await conn.fetchval("SELECT count(*) FROM users") == 0
        finally:
            await conn.close()
    finally:
        await drop_test_database(db)


async def test_contributor_role_data_entry_without_administration(client, env):
    tenant = await onboard(client)
    admin = await admin_headers(client, tenant)
    # Only Tenant Administrators assign the Contributor tenant role.
    carl = await _make_user(client, admin, "carl@acme.com", tenant_role="contributor")
    assert carl["tenant_role"] == "contributor"
    assert (await client.get(f"{API}/users?tenant_role=contributor", headers=admin)).json()["total"] == 1
    tok = (await login(client, tenant["tenant_id"], "carl@acme.com", "UserPassword#2026")).json()
    assert tok["user"]["tenant_role"] == "contributor"
    ctx = env.app.state.tenant_auth.tokens.decode(tok["access_token"])
    assert ctx.is_contributor and not ctx.is_tenant_admin
    assert {"vm:write", "hardware:delete", "vault:write", "vault:reveal", "tasks:write"} <= ctx.permissions
    assert not ctx.permissions & {"users:read", "users:write", "roles:write", "settings:write", "vault:audit",
                                  "tenant:admin"}
    carl_h = _bearer(tok, tenant["tenant_id"])
    assert (await client.get(f"{API}/users", headers=carl_h)).status_code == 403
    assert (await client.get(f"{API}/audit", headers=carl_h)).status_code == 403
    assert (await client.patch(f"{API}/users/{carl['user_id']}", headers=carl_h,
                               json={"tenant_role": "tenant_admin"})).status_code == 403
    assert (await client.get(f"{API}/me", headers=carl_h)).json()["tenant_role"] == "contributor"

    # A Tenant User never holds Vault write/reveal, even if their role grants it.
    power = (await client.post(f"{API}/roles", headers=admin, json={
        "name": "Vault editors", "permissions": {"vault": ["read", "write", "reveal"], "vm": ["read", "write"]}})).json()
    await _make_user(client, admin, "uma@acme.com", role_id=power["role_id"])
    uma = (await login(client, tenant["tenant_id"], "uma@acme.com", "UserPassword#2026")).json()
    perms = env.app.state.tenant_auth.tokens.decode(uma["access_token"]).permissions
    assert "vm:write" in perms and "vault:read" in perms and not perms & {"vault:write", "vault:reveal"}

    # Demoting the last Tenant Administrator to Contributor is refused like any other demotion.
    last = await client.patch(f"{API}/users/{tenant['admin_user_id']}", headers=admin,
                              json={"tenant_role": "contributor"})
    assert last.status_code == 400
    # Promoting the Contributor revokes their session and logs the change.
    resp = await client.patch(f"{API}/users/{carl['user_id']}", headers=admin, json={"tenant_role": "tenant_admin"})
    assert resp.status_code == 200 and (await client.get(f"{API}/me", headers=carl_h)).status_code == 401
    log = (await client.get(f"{API}/audit?action=user.tenant_role_changed", headers=admin)).json()["items"]
    assert log[0]["details"]["changes"]["tenant_role"] == {"from": "contributor", "to": "tenant_admin"}


async def test_directory_lists_active_colleagues_for_any_member(client):
    tenant = await onboard(client)
    admin = await admin_headers(client, tenant)
    await _make_user(client, admin, "dina@acme.com", tenant_role="contributor")
    gone = await _make_user(client, admin, "gone@acme.com")
    await client.patch(f"{API}/users/{gone['user_id']}", headers=admin, json={"is_active": False})
    tok = (await login(client, tenant["tenant_id"], "dina@acme.com", "UserPassword#2026")).json()
    listing = await client.get(f"{API}/directory?q=acme", headers=_bearer(tok, tenant["tenant_id"]))
    assert listing.status_code == 200
    emails = {u["email"] for u in listing.json()["items"]}
    assert "dina@acme.com" in emails and "gone@acme.com" not in emails
    assert set(listing.json()["items"][0]) == {"user_id", "email", "full_name", "is_active"}
