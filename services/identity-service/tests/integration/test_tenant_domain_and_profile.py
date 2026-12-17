"""Personalise Tenant Domain (validation, confirm, DNS TXT verification, audit) and the user's own profile."""

import uuid

from ..conftest import admin_headers, onboard

API = "/api/v1/identity"


async def _user_headers(client, admin, tenant):
    email = f"user-{uuid.uuid4().hex[:6]}@{tenant['slug']}.com"
    resp = await client.post(f"{API}/users", headers=admin, json={
        "email": email, "full_name": "Uma User", "auth_provider": "local", "password": "UserPassword#2026"})
    assert resp.status_code == 201, resp.text
    login = await client.post(f"{API}/auth/login", json={"tenant": tenant["slug"], "email": email,
                                                         "password": "UserPassword#2026"})
    assert login.status_code == 200, login.text
    assert login.json()["user"]["full_name"] == "Uma User"
    return {"Authorization": f"Bearer {login.json()['access_token']}", "X-Tenant-ID": tenant["tenant_id"]}, email


async def test_domain_lifecycle(client, env):
    tenant = await onboard(client)
    admin = await admin_headers(client, tenant)
    domain = f"inventory.{tenant['slug']}.com"

    resp = await client.get(f"{API}/tenant/domain", headers=admin)
    assert resp.status_code == 200 and resp.json()["status"] == "none" and resp.json()["custom_domain"] is None

    # validation and confirmation
    for bad in ["https://x.com/path", "10.0.0.1", "nodot", "-bad.com", "a.local", "*.acme.com", "a..com"]:
        r = await client.put(f"{API}/tenant/domain", headers=admin, json={"domain": bad, "confirm": bad})
        assert r.status_code == 400, (bad, r.text)
    r = await client.put(f"{API}/tenant/domain", headers=admin, json={"domain": domain, "confirm": "other.com"})
    assert r.status_code == 400 and "confirm" in r.text

    r = await client.put(f"{API}/tenant/domain", headers=admin, json={"domain": domain.upper() + ".", "confirm": domain})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["custom_domain"] == domain and body["status"] == "pending"
    assert body["txt_name"] == f"_mystock-challenge.{domain}" and body["txt_value"].startswith("mystock-verify=")

    # not verified yet: sign-in does not recognise the domain
    assert (await client.get(f"{API}/auth/domain-tenant", params={"domain": domain})).status_code == 404
    r = await client.post(f"{API}/tenant/domain/verify", headers=admin)
    assert r.status_code == 200 and r.json()["verified"] is False

    env.dns.txt[body["txt_name"]] = ["unrelated", body["txt_value"]]
    r = await client.post(f"{API}/tenant/domain/verify", headers=admin)
    assert r.status_code == 200 and r.json()["verified"] is True
    assert r.json()["domain"]["status"] == "verified" and r.json()["domain"]["txt_value"] is None
    r = await client.get(f"{API}/auth/domain-tenant", params={"domain": domain})
    assert r.status_code == 200 and r.json() == {"tenant": tenant["slug"]}

    # another tenant cannot take the same domain
    other = await onboard(client)
    other_admin = await admin_headers(client, other)
    r = await client.put(f"{API}/tenant/domain", headers=other_admin, json={"domain": domain, "confirm": domain})
    assert r.status_code == 409

    # removal needs the current domain typed again
    assert (await client.delete(f"{API}/tenant/domain", headers=admin, params={"confirm": "x.com"})).status_code == 400
    r = await client.delete(f"{API}/tenant/domain", headers=admin, params={"confirm": domain})
    assert r.status_code == 200 and r.json()["status"] == "none"
    assert (await client.get(f"{API}/auth/domain-tenant", params={"domain": domain})).status_code == 404

    audit = await client.get(f"{API}/audit", headers=admin, params={"target_type": "tenant"})
    actions = [e["action"] for e in audit.json()["items"]]
    for action in ["tenant.domain_set", "tenant.domain_verify_failed", "tenant.domain_verified", "tenant.domain_removed"]:
        assert action in actions


async def test_domain_changes_are_tenant_admin_only(client):
    tenant = await onboard(client)
    admin = await admin_headers(client, tenant)
    domain = f"portal.{tenant['slug']}.org"
    assert (await client.put(f"{API}/tenant/domain", headers=admin,
                             json={"domain": domain, "confirm": domain})).status_code == 200
    user, _ = await _user_headers(client, admin, tenant)
    # a Tenant User can see the domain but not the TXT token, and cannot change it
    r = await client.get(f"{API}/tenant/domain", headers=user)
    assert r.status_code == 200 and r.json()["custom_domain"] == domain and r.json()["txt_value"] is None
    assert (await client.put(f"{API}/tenant/domain", headers=user,
                             json={"domain": "x." + domain, "confirm": "x." + domain})).status_code == 403
    assert (await client.post(f"{API}/tenant/domain/verify", headers=user)).status_code == 403
    assert (await client.delete(f"{API}/tenant/domain", headers=user, params={"confirm": domain})).status_code == 403


async def test_my_profile(client):
    tenant = await onboard(client)
    admin = await admin_headers(client, tenant)
    r = await client.get(f"{API}/me", headers=admin)
    assert r.status_code == 200, r.text
    me = r.json()
    assert me["email"] == f"admin@{tenant['slug']}.com" and me["username"] == "admin"
    assert me["full_name"] == "Sarah Jenkins" and me["auth_provider"] == "local"
    assert me["tenant_role"] == "tenant_admin" and me["tenant"] == tenant["slug"] and me["role"]
    user, email = await _user_headers(client, admin, tenant)
    me = (await client.get(f"{API}/me", headers=user)).json()
    assert me["email"] == email and me["tenant_role"] == "tenant_user"
