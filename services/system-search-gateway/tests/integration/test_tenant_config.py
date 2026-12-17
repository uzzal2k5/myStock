"""AD/LDAP/SSO and SMTP settings: Tenant Administrator only, isolated per tenant, audited."""

import uuid

import asyncpg
from dynamic_config import DynamicConfigManager, SettingsCipher, user_smtp_category
from tenant_auth import flatten, full_access_matrix
from tenant_auth.testing import make_auth_headers

from ..conftest import API, INTERNAL, KEY

ALL_BUT_ADMIN = flatten(full_access_matrix())  # settings:read/write etc., but no tenant:admin

LDAP_FORM = {
    "enabled": "true", "server_uri": "ldaps://dc01.acme.local:636",
    "bind_dn": "CN=svc-mystock,OU=Service,DC=acme,DC=local", "bind_password": "Svc#Bind!2026",
    "user_search_base": "OU=Staff,DC=acme,DC=local", "user_search_filter": "(userPrincipalName={username})",
    "username_source": "email", "group_search_base": "OU=Groups,DC=acme,DC=local",
}


def _internal(tid):
    return {"X-Internal-Token": INTERNAL, "X-Tenant-ID": str(tid)}


async def _save_signin(client, tid, category, values, remove=None):
    return await client.put(f"/internal/v1/settings/{category}", headers=_internal(tid), json={
        "values": values, "remove": remove or [], "actor_id": str(uuid.uuid4()), "actor_email": "admin@acme.com"})


async def _user(env, tid, admin=False, user_id=None):
    return await make_auth_headers(env.tokens, env.redis, tenant_id=tid, user_id=user_id,
                                   permissions=None if admin else ALL_BUT_ADMIN, tenant_admin=admin)


async def test_admin_saves_directory_form_and_secret_is_encrypted(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    # sign-in methods are not writable through the public settings API (they go through identity's test)
    assert (await client.put(f"{API}/settings/auth_ad", headers=h, json={"values": LDAP_FORM})).status_code == 403
    assert (await client.put(f"{API}/settings/auth_ad/server_uri", headers=h,
                             json={"config_value": "ldaps://x.acme.com"})).status_code == 403
    resp = await _save_signin(client, tid, "auth_ad", LDAP_FORM)
    assert resp.status_code == 200, resp.text
    resp = await client.get(f"{API}/settings?category=auth_ad", headers=h)
    items = {i["config_key"]: i for i in resp.json()["items"]}
    assert items["bind_password"]["is_secret"] and items["bind_password"]["config_value"] == "********"
    assert items["server_uri"]["config_value"] == "ldaps://dc01.acme.local:636"

    conn = await asyncpg.connect(env.db.app_dsn)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.current_tenant', $1, true)", str(tid))
            raw = await conn.fetchval("SELECT config_value FROM tenant_settings WHERE category='auth_ad' "
                                      "AND config_key='bind_password'")
            audit_text = await conn.fetchval("SELECT string_agg(changes::text, ' ') FROM config_audit_log")
    finally:
        await conn.close()
    assert raw != "Svc#Bind!2026" and SettingsCipher(KEY).decrypt(raw) == "Svc#Bind!2026"
    assert "Svc#Bind" not in audit_text

    # re-save with an empty secret keeps the stored one; empty plain value removes the key
    resp = await _save_signin(client, tid, "auth_ad", {"bind_password": "", "group_search_base": "", "connect_timeout": "8"})
    items = resp.json()["settings"]
    assert "bind_password" in items and "group_search_base" not in items and items["connect_timeout"]["value"] == "8"
    assert (await _save_signin(client, tid, "auth_ad", {"connect_timeout": "900"})).status_code == 400
    assert (await _save_signin(client, tid, "auth_ad", {})).status_code == 400
    assert (await _save_signin(client, tid, "smtp", {"host": "x.com"})).status_code == 400

    # the consumer (identity service) decrypts it through DynamicConfigManager
    internal = await client.get("/internal/v1/settings/auth_ad", headers={"X-Internal-Token": INTERNAL,
                                                                          "X-Tenant-ID": str(tid)})
    raw_payload = internal.json()["settings"]

    async def loader(tenant_id, category):
        return raw_payload

    values = await DynamicConfigManager(env.redis, SettingsCipher(KEY), loader=loader).get_category(uuid.uuid4(), "x")
    assert values["bind_password"] == "Svc#Bind!2026"


async def test_tenant_user_cannot_see_or_change_admin_categories(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    await client.put(f"{API}/settings/smtp", headers=h, json={"values": {
        "host": "smtp.acme.com", "port": "587", "security": "starttls", "from_address": "it@acme.com",
        "username": "it@acme.com", "password": "MailPass#1"}})
    await client.put(f"{API}/settings/urls/portal_url", headers=h, json={"config_value": "https://it.acme.com"})
    user = await _user(env, tid)

    listing = (await client.get(f"{API}/settings", headers=user)).json()
    assert {i["category"] for i in listing["items"]} == {"urls"}
    assert "smtp" not in listing["known_categories"] and "smtp" in listing["admin_categories"]
    for call in (
        client.get(f"{API}/settings?category=smtp", headers=user),
        client.put(f"{API}/settings/smtp/host", headers=user, json={"config_value": "evil.com"}),
        client.put(f"{API}/settings/auth_sso", headers=user, json={"values": {"azure.client_id": "x"}}),
        client.put(f"{API}/settings/auth_ldap", headers=user, json={"values": LDAP_FORM}),
        client.delete(f"{API}/settings/smtp/host", headers=user),
        client.get(f"{API}/audit", headers=user),
    ):
        assert (await call).status_code == 403
    # non-admin categories still follow settings:write
    ok = await client.put(f"{API}/settings/urls/portal_url", headers=user, json={"config_value": "https://x.acme.com"})
    assert ok.status_code == 200


async def test_other_tenant_admin_cannot_reach_config(client, env, tenant):
    h = tenant["headers"]
    resp = await _save_signin(client, tenant["tenant_id"], "auth_sso", {
        "provider": "azure", "client_id": "abc", "client_secret": "s3cr3t",
        "authorization_endpoint": "https://login.microsoftonline.com/t/oauth2/v2.0/authorize"})
    assert resp.status_code == 200, resp.text
    assert (await client.get(f"{API}/settings?category=auth_sso", headers=h)).json()["total"] == 4
    other = await _user(env, uuid.uuid4(), admin=True)
    assert (await client.get(f"{API}/settings?category=auth_sso", headers=other)).json()["total"] == 0
    assert (await client.get(f"{API}/audit", headers=other)).json()["total"] == 0
    spoof = {**other, "X-Tenant-ID": str(tenant["tenant_id"])}
    assert (await client.get(f"{API}/settings", headers=spoof)).status_code == 403


async def test_every_change_is_audited(client, env, tenant):
    h = tenant["headers"]
    await client.put(f"{API}/settings/smtp/host", headers=h, json={"config_value": "smtp1.acme.com"})
    await client.put(f"{API}/settings/smtp/host", headers=h, json={"config_value": "smtp2.acme.com"})
    await client.put(f"{API}/settings/smtp/password", headers=h, json={"config_value": "Pw#123456"})
    await client.delete(f"{API}/settings/smtp/host", headers=h)
    log = (await client.get(f"{API}/audit?category=smtp", headers=h)).json()
    assert [e["action"] for e in log["items"]][:4] == ["settings.deleted", "settings.updated",
                                                       "settings.updated", "settings.updated"]
    assert log["items"][2]["changes"]["host"] == {"from": "smtp1.acme.com", "to": "smtp2.acme.com"}
    assert log["items"][1]["changes"]["password"] == {"from": None, "to": "(secret changed)"}
    assert log["items"][0]["changes"]["host"] == {"from": "smtp2.acme.com", "to": None}
    assert log["items"][0]["actor_email"] == "tester@example.com"


async def test_personal_smtp_override(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    uid = uuid.uuid4()
    me = await _user(env, tid, user_id=uid)
    mine = {"host": "smtp.personal.com", "port": "465", "security": "ssl", "username": "me@acme.com",
            "password": "MyPass#99", "from_address": "me@acme.com"}

    assert (await client.get(f"{API}/me/smtp", headers=me)).json() == {"allowed": False, "configured": False,
                                                                       "values": {}}
    assert (await client.put(f"{API}/me/smtp", headers=me, json=mine)).status_code == 403
    # the admin allows personal SMTP
    await client.put(f"{API}/settings/smtp/allow_user_override", headers=h, json={"config_value": "true"})
    assert (await client.put(f"{API}/me/smtp", headers=me, json={"port": "465"})).status_code == 400
    resp = await client.put(f"{API}/me/smtp", headers=me, json=mine)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["allowed"] and body["configured"] and body["values"]["password"] == "********"
    # personal settings are hidden from the tenant listing and cannot be written through it
    assert all(not i["category"].startswith("user_smtp.") for i in
               (await client.get(f"{API}/settings", headers=h)).json()["items"])
    assert (await client.put(f"{API}/settings/{user_smtp_category(uid)}/host", headers=h,
                             json={"config_value": "evil.com"})).status_code == 403
    # another user sees nothing of mine
    other = await _user(env, tid)
    assert (await client.get(f"{API}/me/smtp", headers=other)).json()["configured"] is False
    # the internal API serves it to the communication service
    raw = (await client.get(f"/internal/v1/settings/{user_smtp_category(uid)}",
                            headers={"X-Internal-Token": INTERNAL, "X-Tenant-ID": str(tid)})).json()["settings"]
    assert raw["host"]["value"] == "smtp.personal.com" and raw["password"]["is_secret"]
    log = (await client.get(f"{API}/audit", headers=h)).json()["items"]
    assert log[0]["action"] == "user_smtp.updated" and "MyPass" not in str(log[0])

    assert (await client.delete(f"{API}/me/smtp", headers=me)).status_code == 204
    assert (await client.get(f"{API}/me/smtp", headers=me)).json()["configured"] is False
    assert (await client.get(f"{API}/audit", headers=h)).json()["items"][0]["action"] == "user_smtp.deleted"


SSO_FORM = {
    "provider": "azure", "client_id": "app-id", "client_secret": "s3cr3t",
    "authorization_endpoint": "https://login.microsoftonline.com/t/oauth2/v2.0/authorize",
    "token_endpoint": "https://login.microsoftonline.com/t/oauth2/v2.0/token",
    "userinfo_endpoint": "https://graph.microsoft.com/oidc/userinfo",
    "redirect_uri": "https://mystock.acme.com/login/sso/callback",
}


async def test_only_one_sign_in_method_is_active(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    # required fields are checked before a method can be enabled
    bad = await _save_signin(client, tid, "auth_sso", {"enabled": "true", "provider": "azure"})
    assert bad.status_code == 400 and "client_id" in bad.json()["detail"]
    assert (await client.get(f"{API}/settings?category=auth_sso", headers=h)).json()["total"] == 0  # rolled back
    groups_without_service_account = await _save_signin(client, tid, "auth_ldap", {
        "enabled": "true", "server_uri": "ldaps://ldap.acme.com",
        "bind_dn_template": "uid={username},dc=acme", "allowed_group_cn": "Portal"})
    assert groups_without_service_account.status_code == 400

    assert (await _save_signin(client, tid, "auth_ad", {**LDAP_FORM, "enabled": "true",
                                                         "allowed_group_cn": "IT-Portal-Users"})).status_code == 200
    assert (await _save_signin(client, tid, "auth_sso", {**SSO_FORM, "enabled": "true"})).status_code == 200

    async def enabled(cat):
        items = (await client.get(f"{API}/settings?category={cat}", headers=h)).json()["items"]
        return next((i["config_value"] for i in items if i["config_key"] == "enabled"), None)

    assert await enabled("auth_sso") == "true" and await enabled("auth_ad") == "false"
    log = (await client.get(f"{API}/audit", headers=h)).json()["items"]
    assert log[0]["action"] in ("signin.updated", "signin.disabled")
    off = next(e for e in log if e["action"] == "signin.disabled")
    assert off["category"] == "auth_ad" and "only one sign-in method" in off["changes"]["reason"]
    # another tenant is untouched
    other = uuid.uuid4()
    assert (await _save_signin(client, other, "auth_ldap", {"server_uri": "ldaps://x.other.com",
                                                             "bind_dn_template": "uid={username},dc=o",
                                                             "enabled": "true"})).status_code == 200
    assert await enabled("auth_sso") == "true"
    group_map = await _save_signin(client, tid, "auth_ad", {"group_role_map": '[{"group": "Helpdesk"}]'})
    assert group_map.status_code == 400
