"""Sign-in configuration: one external method per tenant, test before enable, group-based
directory access, local sign-in restricted to break-glass Tenant Administrators, audit trail."""

import json
import uuid

from ..conftest import ADMIN_PASSWORD, admin_headers, login, onboard

API = "/api/v1/identity"
AD_FORM = {"server_uri": "ldaps://dc01.acme.local", "bind_dn": "CN=svc,DC=acme,DC=local",
           "bind_password": "svc-pass", "user_search_base": "OU=Staff,DC=acme,DC=local",
           "user_search_filter": "(sAMAccountName={username})", "allowed_group_cn": "IT-Portal-Users",
           "admin_group_cn": "IT-Portal-Admins"}
SSO_FORM = {"provider": "okta", "display_name": "Okta", "client_id": "cid", "client_secret": "s3cret",
            "authorization_endpoint": "https://acme.okta.com/oauth2/v1/authorize",
            "token_endpoint": "https://acme.okta.com/oauth2/v1/token",
            "userinfo_endpoint": "https://acme.okta.com/oauth2/v1/userinfo",
            "redirect_uri": "https://mystock.acme.com/login/sso/callback"}


def _bearer(tok: dict, tenant: str) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}", "X-Tenant-ID": tenant}


async def _user(client, headers, email, password="UserPassword#2026", **extra):
    resp = await client.post(f"{API}/users", headers=headers, json={
        "email": email, "auth_provider": "local", "password": password, **extra})
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _audit(client, headers, **params):
    resp = await client.get(f"{API}/audit", headers=headers, params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


async def test_only_tenant_admins_configure_sign_in(client, env):
    tenant = await onboard(client)
    headers = await admin_headers(client, tenant)
    await _user(client, headers, "staff@acme.com")
    tok = (await login(client, tenant["tenant_id"], "staff@acme.com", "UserPassword#2026")).json()
    user = _bearer(tok, tenant["tenant_id"])
    assert (await client.get(f"{API}/sign-in", headers=user)).status_code == 403
    assert (await client.put(f"{API}/sign-in/ad", headers=user, json={"values": AD_FORM})).status_code == 403
    assert (await client.post(f"{API}/sign-in/ad/test", headers=user, json={})).status_code == 403
    assert (await client.put(f"{API}/sign-in/saml", headers=headers, json={})).status_code == 422

    status = (await client.get(f"{API}/sign-in", headers=headers)).json()
    assert status["active_method"] is None
    assert [m["method"] for m in status["methods"]] == ["ad", "ldap", "sso"]
    assert not any(m["enabled"] or m["configured"] for m in status["methods"])


async def test_save_test_enable_and_single_active_method(client, env):
    tenant = await onboard(client)
    tid = tenant["tenant_id"]
    headers = await admin_headers(client, tenant)

    # required fields are validated before anything is stored
    resp = await client.put(f"{API}/sign-in/ad", headers=headers, json={"values": {"server_uri": "ldaps://x"}})
    assert resp.status_code == 400 and "service account" in resp.json()["detail"]
    resp = await client.put(f"{API}/sign-in/sso", headers=headers, json={"values": {"provider": "okta"}})
    assert resp.status_code == 400 and "client_id" in resp.json()["detail"]

    # saved but disabled
    resp = await client.put(f"{API}/sign-in/ad", headers=headers, json={"values": AD_FORM, "enabled": False})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["message"].endswith("Everyone signs in with portal passwords.") and body["test"] is None
    ad = next(m for m in body["methods"] if m["method"] == "ad")
    assert ad["configured"] and not ad["enabled"] and ad["values"]["bind_password"] == "********"

    # test connection: the masked secret keeps the saved one
    resp = await client.post(f"{API}/sign-in/ad/test", headers=headers,
                             json={"values": {**AD_FORM, "bind_password": "********"}})
    assert resp.status_code == 200 and resp.json()["ok"]
    assert env.directory.tested[-1]["bind_password"] == "svc-pass"

    # enabling is refused while the test fails
    env.directory.test_ok = False
    try:
        resp = await client.put(f"{API}/sign-in/ad", headers=headers, json={"values": {}, "enabled": True})
        assert resp.status_code == 400 and resp.json()["detail"].startswith("Not enabled: the connection test")
        failed = await client.post(f"{API}/sign-in/ad/test", headers=headers, json={})
        assert failed.json()["ok"] is False and "bind failed" in failed.json()["summary"]
    finally:
        env.directory.test_ok = True
    assert (await client.get(f"{API}/sign-in", headers=headers)).json()["active_method"] is None

    resp = await client.put(f"{API}/sign-in/ad", headers=headers, json={"values": {}, "enabled": True})
    assert resp.status_code == 200 and resp.json()["active_method"] == "ad" and resp.json()["test"]["ok"]
    assert "local Tenant Administrators can still use their password" in resp.json()["message"]
    assert (await client.get(f"{API}/auth/methods", params={"tenant": tenant["slug"]})).json() == {
        "method": "ad", "label": "Microsoft Active Directory", "sso_provider": None}

    # enabling SSO switches AD off: only one active method
    resp = await client.put(f"{API}/sign-in/sso", headers=headers, json={"values": SSO_FORM, "enabled": True})
    assert resp.status_code == 200, resp.text
    status = resp.json()
    assert status["active_method"] == "sso"
    assert [m["method"] for m in status["methods"] if m["enabled"]] == ["sso"]
    assert (await client.get(f"{API}/auth/methods", params={"tenant": tenant["slug"]})).json() == {
        "method": "sso", "label": "Okta", "sso_provider": "okta"}
    env.oidc.test_ok = False
    try:
        bad = await client.put(f"{API}/sign-in/sso", headers=headers, json={"values": {}, "enabled": True})
        assert bad.status_code == 400 and "client credentials rejected" in bad.json()["detail"].lower()
    finally:
        env.oidc.test_ok = True

    # other tenants are untouched
    other = await onboard(client)
    assert (await client.get(f"{API}/auth/methods", params={"tenant": other["slug"]})).json()["method"] == "local"
    assert (await client.get(f"{API}/auth/methods", params={"tenant": "no-such-tenant"})).json()["method"] == "local"
    other_status = (await client.get(f"{API}/sign-in", headers=await admin_headers(client, other))).json()
    assert other_status["active_method"] is None

    actions = [e["action"] for e in await _audit(client, headers, target_type="signin")]
    assert {"signin.tested", "signin.enable_blocked"} <= set(actions)
    # secrets never reach the audit log
    assert "svc-pass" not in json.dumps(await _audit(client, headers)) and env.writer.saves[-1][0] == tid


async def test_local_sign_in_restricted_with_break_glass_admin(client, env):
    tenant = await onboard(client)
    tid = tenant["tenant_id"]
    headers = await admin_headers(client, tenant)
    await _user(client, headers, "regular@acme.com")
    staff = (await login(client, tid, "regular@acme.com", "UserPassword#2026")).json()

    env.config.set(tid, "auth_ldap", {"enabled": "true", "server_uri": "ldaps://ldap"})
    resp = await login(client, tid, "regular@acme.com", "UserPassword#2026")
    assert resp.status_code == 401 and "signs in with LDAP" in resp.json()["detail"]
    # the regular user's existing session can't be refreshed with a portal password any more
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": staff["refresh_token"]})).status_code == 401
    # break-glass: the local Tenant Administrator still signs in, and can refresh
    admin = await login(client, tid, f"admin@{tenant['slug']}.com", ADMIN_PASSWORD)
    assert admin.status_code == 200
    assert (await client.post(f"{API}/auth/refresh",
                              json={"refresh_token": admin.json()["refresh_token"]})).status_code == 200

    # settings unreachable: fail closed for regular users, admins still get in
    env.config.fail = True
    try:
        resp = await login(client, tid, "regular@acme.com", "UserPassword#2026")
        assert resp.status_code == 401 and "temporarily unavailable" in resp.json()["detail"]
        assert (await login(client, tid, f"admin@{tenant['slug']}.com", ADMIN_PASSWORD)).status_code == 200
    finally:
        env.config.fail = False

    # the regular user signs in through LDAP; their portal account moves to the directory
    env.directory.accounts["regular@acme.com"] = "DirectoryPass#1"
    resp = await login(client, tid, "regular@acme.com", "DirectoryPass#1", "ldap")
    assert resp.status_code == 200 and resp.json()["user"]["auth_provider"] == "ldap"
    # method must be the enabled one
    resp = await login(client, tid, "regular@acme.com", "DirectoryPass#1", "ad")
    assert resp.status_code == 401 and "not enabled" in resp.json()["detail"]

    # disabling the method brings portal passwords back for everyone still local
    env.config.set(tid, "auth_ldap", {"enabled": "false"})
    await _user(client, headers, "later@acme.com")
    assert (await login(client, tid, "later@acme.com", "UserPassword#2026")).status_code == 200

    failures = await _audit(client, headers, target_type="auth")
    reasons = {e["details"]["reason"] for e in failures if e["action"] == "auth.login_failed"}
    assert {"local_sign_in_disabled", "method_not_enabled"} <= reasons
    assert all(e["details"].get("method") for e in failures)
    users = await _audit(client, headers, target_type="user")
    assert any(e["action"] == "user.synced_from_directory" for e in users)


async def test_group_based_directory_access_and_role_mapping(client, env):
    tenant = await onboard(client)
    tid = tenant["tenant_id"]
    headers = await admin_headers(client, tenant)
    roles = (await client.get(f"{API}/roles", headers=headers)).json()["items"]
    viewer = (await client.post(f"{API}/roles", headers=headers,
                                json={"name": "Viewer", "permissions": {"users": ["read"]}})).json()
    assert viewer["role_id"] and roles
    env.config.set(tid, "auth_ad", {
        "enabled": "true", "allowed_group_cn": "IT-Portal-Users", "admin_group_cn": "IT-Portal-Admins",
        "group_role_map": json.dumps([{"group": "Auditors", "role_id": viewer["role_id"]}])})
    pw = "DirectoryPass#1"
    for email, groups in (("outsider@acme.com", ["Sales"]), ("member@acme.com", ["IT-Portal-Users"]),
                          ("auditor@acme.com", ["IT-Portal-Users", "Auditors"]),
                          ("boss@acme.com", ["IT-Portal-Admins"])):
        env.directory.accounts[email] = pw
        env.directory.groups[email] = set(groups)

    resp = await login(client, tid, "outsider@acme.com", pw, "ad")
    assert resp.status_code == 401 and "not in a group allowed" in resp.json()["detail"]

    member = (await login(client, tid, "member@acme.com", pw, "ad")).json()["user"]
    assert member["role"] == "Tenant User" and member["tenant_role"] == "tenant_user"
    auditor = (await login(client, tid, "auditor@acme.com", pw, "ad")).json()["user"]
    assert auditor["role"] == "Viewer"
    boss = await login(client, tid, "boss@acme.com", pw, "ad")
    assert boss.json()["user"]["tenant_role"] == "tenant_admin"

    # group membership is re-checked on every sign-in: removed from the admin group -> demoted
    env.directory.groups["boss@acme.com"] = {"IT-Portal-Users"}
    boss_tok = boss.json()
    again = (await login(client, tid, "boss@acme.com", pw, "ad")).json()["user"]
    assert again["tenant_role"] == "tenant_user"
    # the old admin token was revoked by the change
    assert (await client.get(f"{API}/users", headers=_bearer(boss_tok, tid))).status_code == 401
    # removed from every allowed group -> refused
    env.directory.groups["member@acme.com"] = set()
    assert (await login(client, tid, "member@acme.com", pw, "ad")).status_code == 401

    actions = [e["action"] for e in await _audit(client, headers, target_type="user")]
    assert actions.count("user.provisioned") == 3 and "user.synced_from_directory" in actions


async def test_sso_converts_regular_local_users_but_not_admins(client, env):
    tenant = await onboard(client)
    tid = tenant["tenant_id"]
    headers = await admin_headers(client, tenant)
    await _user(client, headers, "sso.user@acme.com")
    resp = await client.get(f"{API}/auth/sso/okta/authorize", params={"tenant": tenant["slug"]})
    state = resp.headers["location"].split("state=")[1].split("&")[0]
    env.oidc.email = "sso.user@acme.com"
    done = await client.post(f"{API}/auth/sso/okta/callback", json={"code": "c", "state": state})
    assert done.status_code == 200 and done.json()["user"]["auth_provider"] == "sso"

    # a local Tenant Administrator is never taken over by SSO
    env.oidc.email = f"admin@{tenant['slug']}.com"
    resp = await client.get(f"{API}/auth/sso/okta/authorize", params={"tenant": tenant["slug"]})
    state = resp.headers["location"].split("state=")[1].split("&")[0]
    assert (await client.post(f"{API}/auth/sso/okta/callback", json={"code": "c", "state": state})).status_code == 401
    # unknown identity without JIT
    env.oidc.email = "stranger@acme.com"
    resp = await client.get(f"{API}/auth/sso/okta/authorize", params={"tenant": tenant["slug"]})
    state = resp.headers["location"].split("state=")[1].split("&")[0]
    assert (await client.post(f"{API}/auth/sso/okta/callback", json={"code": "c", "state": state})).status_code == 401
    env.oidc.email = "sso.user@acme.com"
    reasons = {e["details"]["reason"] for e in await _audit(client, headers, target_type="auth")}
    assert {"provider_mismatch", "no_account"} <= reasons


async def test_last_local_admin_cannot_be_removed(client, env):
    tenant = await onboard(client)
    headers = await admin_headers(client, tenant)
    admin_id = tenant["admin_user_id"]
    resp = await client.patch(f"{API}/users/{admin_id}", headers=headers, json={"tenant_role": "tenant_user"})
    assert resp.status_code == 400
    resp = await client.patch(f"{API}/users/{admin_id}", headers=headers, json={"is_active": False})
    assert resp.status_code == 400
    # a directory admin does not count as break-glass
    env.config.set(tenant["tenant_id"], "auth_ad", {"enabled": "true", "admin_group_cn": "admins"})
    env.directory.accounts["dir.admin@acme.com"] = "DirPass#2026"
    env.directory.groups["dir.admin@acme.com"] = {"admins"}
    assert (await login(client, tenant["tenant_id"], "dir.admin@acme.com", "DirPass#2026", "ad")).status_code == 200
    assert (await client.patch(f"{API}/users/{admin_id}", headers=headers,
                               json={"tenant_role": "tenant_user"})).status_code == 400
    # with a second local admin, the first may step down
    second = await _user(client, headers, f"second.admin@{tenant['slug']}.com", tenant_role="tenant_admin")
    assert second["tenant_role"] == "tenant_admin"
    resp = await client.patch(f"{API}/users/{admin_id}", headers=headers, json={"tenant_role": "tenant_user"})
    assert resp.status_code == 200, resp.text
    assert uuid.UUID(admin_id)


async def test_local_users_cannot_be_added_while_a_directory_is_enabled(client, env):
    tenant = await onboard(client)
    tid = tenant["tenant_id"]
    headers = await admin_headers(client, tenant)
    env.config.set(tid, "auth_ldap", {**AD_FORM, "enabled": "true"})
    blocked = await client.post(f"{API}/users", headers={**headers, "X-Forwarded-For": "192.0.2.44"}, json={
        "email": "local@acme.com", "auth_provider": "local", "password": "UserPassword#2026"})
    assert blocked.status_code == 409 and "LDAP" in blocked.json()["detail"]
    sso_user = await client.post(f"{API}/users", headers=headers, json={"email": "pre@acme.com",
                                                                       "auth_provider": "sso"})
    assert sso_user.status_code == 201
    entry = (await _audit(client, headers, action="user.created"))[0]
    assert entry["details"]["email"] == "pre@acme.com"
    assert entry["user_agent"] and entry["correlation_id"]
    env.config.set(tid, "auth_ldap", {})
    env.config.set(tid, "auth_sso", {**SSO_FORM, "enabled": "true"})  # SSO alone keeps local users
    allowed = await client.post(f"{API}/users", headers={**headers, "X-Forwarded-For": "192.0.2.44"}, json={
        "email": "local@acme.com", "auth_provider": "local", "password": "UserPassword#2026"})
    assert allowed.status_code == 201
    entry = (await _audit(client, headers, action="user.created"))[0]
    assert entry["details"]["email"] == "local@acme.com" and entry["source_ip"] == "192.0.2.44"
