"""Role-based Vault access: Tenant Admin / Contributor / Tenant User, Global vs Private, sharing."""

import uuid

from ..conftest import API, headers_for

SECRET = "S3cret!Pa55word-xyz"


def cred(title, kind, **extra):
    return {"title": title, "target_url": "10.0.0.5", "username": "svc-admin", "password": SECRET,
            "credential_type": kind, **extra}


async def make_tenant(env):
    tid = uuid.uuid4()
    admin, admin_id = await headers_for(env, tid, "tenant_admin", "Admin")
    alice, alice_id = await headers_for(env, tid, "contributor", "Alice")
    bob, bob_id = await headers_for(env, tid, "contributor", "Bob")
    user, user_id = await headers_for(env, tid, "tenant_user", "Uma")
    return type("T", (), dict(tid=tid, admin=admin, alice=alice, bob=bob, user=user, admin_id=admin_id,
                              alice_id=alice_id, bob_id=bob_id, user_id=user_id))


async def audit(client, t, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return (await client.get(f"{API}/audit-logs?limit=100&{query}", headers=t.admin)).json()["items"]


async def reveal(client, headers, vid, purpose="reveal"):
    return await client.post(f"{API}/credentials/{vid}/reveal", headers=headers,
                             json={"reason": "access control test", "purpose": purpose})


async def test_tenant_user_sees_global_records_masked_and_never_secrets(client, env):
    t = await make_tenant(env)
    g = (await client.post(f"{API}/credentials", headers=t.alice, json=cred("Core switch", "global"))).json()
    p = (await client.post(f"{API}/credentials", headers=t.alice, json=cred("Alice private", "private"))).json()
    assert g["credential_type"] == "global" and p["credential_type"] == "private"
    assert g["access"] == {"can_reveal": True, "can_copy": True, "can_edit": True, "can_delete": True,
                           "can_share": False}

    listing = await client.get(f"{API}/credentials", headers=t.user)
    body = listing.json()
    assert [i["title"] for i in body["items"]] == ["Core switch"]  # Private credential not listed
    item = body["items"][0]
    assert item["username"] == "********" and item["username_masked"] is True
    assert "svc-admin" not in listing.text and SECRET not in listing.text
    assert item["access"] == {"can_reveal": False, "can_copy": False, "can_edit": False, "can_delete": False,
                              "can_share": False}
    single = await client.get(f"{API}/credentials/{g['vault_id']}", headers=t.user)
    assert single.status_code == 200 and "svc-admin" not in single.text
    # Usernames can't be probed through search either.
    assert (await client.get(f"{API}/credentials?q=svc-admin", headers=t.user)).json()["total"] == 0
    assert (await client.get(f"{API}/credentials?q=svc-admin", headers=t.alice)).json()["total"] == 2

    # No reveal, copy, add, change or delete, whatever the client sends; every attempt is audited.
    for purpose in ("reveal", "copy"):
        r = await reveal(client, t.user, g["vault_id"], purpose)
        assert r.status_code == 403 and SECRET not in r.text
    assert (await client.post(f"{API}/credentials", headers=t.user, json=cred("x", "global"))).status_code == 403
    assert (await client.patch(f"{API}/credentials/{g['vault_id']}", headers=t.user,
                               json={"title": "y"})).status_code == 403
    assert (await client.delete(f"{API}/credentials/{g['vault_id']}", headers=t.user)).status_code == 403
    assert (await client.get(f"{API}/share-recipients", headers=t.user)).status_code == 403
    assert (await client.get(f"{API}/credentials/{p['vault_id']}", headers=t.user)).status_code == 404

    denied = await audit(client, t, action="denied", actor_user_id=t.user_id)
    assert len(denied) == 7
    assert {e["vault_id"] for e in denied} == {g["vault_id"], p["vault_id"], None}
    assert all(SECRET not in str(e) and "svc-admin" not in str(e) for e in denied)


async def test_private_credentials_are_isolated_between_contributors(client, env):
    t = await make_tenant(env)
    mine = (await client.post(f"{API}/credentials", headers=t.alice, json=cred("Alice only", "private"))).json()
    shared = (await client.post(f"{API}/credentials", headers=t.alice, json=cred("Team", "global"))).json()
    vid = mine["vault_id"]

    assert [i["title"] for i in (await client.get(f"{API}/credentials", headers=t.bob)).json()["items"]] == ["Team"]
    assert (await client.get(f"{API}/credentials/{vid}", headers=t.bob)).status_code == 404
    assert (await reveal(client, t.bob, vid)).status_code == 404
    assert (await client.patch(f"{API}/credentials/{vid}", headers=t.bob, json={"title": "mine"})).status_code == 404
    assert (await client.delete(f"{API}/credentials/{vid}", headers=t.bob)).status_code == 404
    assert (await client.post(f"{API}/credentials/{vid}/shares", headers=t.bob,
                              json={"user_ids": [str(t.bob_id)]})).status_code == 404

    # Bob can use Alice's Global credential but not change it.
    r = await reveal(client, t.bob, shared["vault_id"], "copy")
    assert r.status_code == 200 and r.json()["password"] == SECRET and r.json()["username"] == "svc-admin"
    assert (await client.patch(f"{API}/credentials/{shared['vault_id']}", headers=t.bob,
                               json={"title": "x"})).status_code == 403
    assert (await client.delete(f"{API}/credentials/{shared['vault_id']}", headers=t.bob)).status_code == 403

    # Tenant Administrators keep access to every Private credential.
    assert {i["title"] for i in (await client.get(f"{API}/credentials", headers=t.admin)).json()["items"]} == {
        "Alice only", "Team"}
    assert (await reveal(client, t.admin, vid)).json()["password"] == SECRET
    renamed = await client.patch(f"{API}/credentials/{vid}", headers=t.admin, json={"title": "Renamed by admin"})
    assert renamed.status_code == 200 and renamed.json()["is_owner"] is False

    actions = [(e["action"], e["actor_user_id"]) for e in await audit(client, t, vault_id=vid)]
    assert ("denied", str(t.bob_id)) in actions and ("reveal", str(t.admin_id)) in actions
    copies = await audit(client, t, action="copy")
    assert [e["actor_user_id"] for e in copies] == [str(t.bob_id)]
    # The Vault audit trail is for Tenant Administrators only.
    assert (await client.get(f"{API}/audit-logs", headers=t.alice)).status_code == 403


async def test_sharing_and_revoking(client, env):
    t = await make_tenant(env)
    body = cred("DB root", "private", share_with=[str(t.bob_id), str(t.user_id)])
    c = (await client.post(f"{API}/credentials", headers=t.alice, json=body)).json()
    vid = c["vault_id"]
    assert {s["name"] for s in c["shared_with"]} == {"Bob", "Uma"} and c["access"]["can_share"] is True

    as_bob = (await client.get(f"{API}/credentials/{vid}", headers=t.bob)).json()
    assert as_bob["shared_with_me"] is True and as_bob["shared_with"] == [] and as_bob["username"] == "svc-admin"
    assert as_bob["access"]["can_reveal"] is True and as_bob["access"]["can_edit"] is False
    assert (await reveal(client, t.bob, vid, "copy")).status_code == 200
    # Recipients can't re-share; Tenant Users who received it still see everything masked.
    assert (await client.post(f"{API}/credentials/{vid}/shares", headers=t.bob,
                              json={"user_ids": [str(t.admin_id)]})).status_code == 403
    as_user = (await client.get(f"{API}/credentials/{vid}", headers=t.user)).json()
    assert as_user["username"] == "********" and as_user["shared_with_me"] is True
    assert (await reveal(client, t.user, vid)).status_code == 403

    # Validation: only active members of the same tenant, not yourself, Private credentials only.
    assert (await client.post(f"{API}/credentials/{vid}/shares", headers=t.alice,
                              json={"user_ids": [str(uuid.uuid4())]})).status_code == 400
    assert (await client.post(f"{API}/credentials/{vid}/shares", headers=t.alice,
                              json={"user_ids": [str(t.alice_id)]})).status_code == 400
    assert (await client.post(f"{API}/credentials", headers=t.alice,
                              json=cred("g", "global", share_with=[str(t.bob_id)]))).status_code == 400
    recipients = (await client.get(f"{API}/share-recipients", headers=t.alice)).json()
    assert {r["name"] for r in recipients} == {"Admin", "Bob", "Uma"}

    # Revoke: the owner (or an admin) removes one person; they lose access at once.
    revoked = await client.delete(f"{API}/credentials/{vid}/shares/{t.bob_id}", headers=t.alice)
    assert revoked.status_code == 200 and [s["name"] for s in revoked.json()["shared_with"]] == ["Uma"]
    assert (await client.get(f"{API}/credentials/{vid}", headers=t.bob)).status_code == 404
    assert (await client.delete(f"{API}/credentials/{vid}/shares/{t.bob_id}", headers=t.alice)).status_code == 404
    again = await client.post(f"{API}/credentials/{vid}/shares", headers=t.admin, json={"user_ids": [str(t.bob_id)]})
    assert again.status_code == 200 and len(again.json()["shared_with"]) == 2

    # Making it Global drops the per-person shares (everyone sees Global credentials anyway).
    made_global = await client.patch(f"{API}/credentials/{vid}", headers=t.alice, json={"credential_type": "global"})
    assert made_global.json()["credential_type"] == "global" and made_global.json()["shared_with"] == []
    assert (await client.post(f"{API}/credentials/{vid}/shares", headers=t.alice,
                              json={"user_ids": [str(t.bob_id)]})).status_code == 400

    log = await audit(client, t, vault_id=vid)
    shares = [(e["action"], e["subject_user_id"]) for e in log if e["action"] in ("share", "unshare")]
    assert shares.count(("share", str(t.bob_id))) == 2 and ("unshare", str(t.user_id)) in shares
    assert sum(1 for a, _ in shares if a == "unshare") == 3
    assert all(SECRET not in str(e) for e in log)


async def test_owner_deletes_and_filters(client, env):
    t = await make_tenant(env)
    a = (await client.post(f"{API}/credentials", headers=t.alice, json=cred("A", "private"))).json()
    (await client.post(f"{API}/credentials", headers=t.alice, json=cred("B", "global"))).json()
    privates = (await client.get(f"{API}/credentials?credential_type=private", headers=t.alice)).json()
    assert [i["title"] for i in privates["items"]] == ["A"]
    assert (await client.delete(f"{API}/credentials/{a['vault_id']}", headers=t.alice)).status_code == 204
    assert (await client.get(f"{API}/credentials/{a['vault_id']}", headers=t.alice)).status_code == 404


async def test_audit_rows_name_actor_and_title_but_no_secrets(client, env):
    t = await make_tenant(env)
    c = (await client.post(f"{API}/credentials", headers=t.alice,
                           json=cred("Edge router", "private", share_with=[str(t.bob_id)]))).json()
    await reveal(client, t.bob, c["vault_id"], "copy")
    await client.delete(f"{API}/credentials/{c['vault_id']}/shares/{t.bob_id}", headers=t.alice)
    await client.delete(f"{API}/credentials/{c['vault_id']}", headers=t.alice)
    log = await audit(client, t, vault_id=c["vault_id"])
    assert [e["action"] for e in log] == ["delete", "unshare", "copy", "share", "create"]
    assert all(e["credential_title"] == "Edge router" for e in log)
    assert log[2]["actor_email"] == "bob@example.com" and log[3]["reason"] == "shared with Bob"
    assert log[1]["reason"] == "stopped sharing with Bob"
    assert all(SECRET not in str(e) and "svc-admin" not in str(e) for e in log)
