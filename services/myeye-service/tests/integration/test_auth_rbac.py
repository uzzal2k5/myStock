from tests.conftest import ADMIN_PASSWORD, API, login, make_operator


async def test_login_requires_valid_credentials(env):
    resp = await env.client.post(f"{API}/auth/login", json={"username": "root-admin", "password": "wrong"})
    assert resp.status_code == 401
    assert resp.json()["error_code"] == "UNAUTHORIZED"


async def test_unauthenticated_requests_are_refused(env):
    assert (await env.client.get(f"{API}/overview")).status_code == 401


async def test_me_reports_role_and_permissions(env, admin, viewer):
    me = (await env.client.get(f"{API}/auth/me", headers=admin)).json()
    assert me["role"] == "admin" and "operator:manage" in me["permissions"]
    me = (await env.client.get(f"{API}/auth/me", headers=viewer)).json()
    assert me["role"] == "viewer" and "action:execute" not in me["permissions"]


async def test_viewer_cannot_act_or_read_logs(env, viewer):
    assert (await env.client.get(f"{API}/overview", headers=viewer)).status_code == 200
    resp = await env.client.post(f"{API}/components/api-one/actions", headers=viewer,
                                 json={"action": "restart", "reason": "testing permissions", "confirm": True})
    assert resp.status_code == 403
    assert (await env.client.get(f"{API}/logs", headers=viewer)).status_code == 403
    assert (await env.client.get(f"{API}/audit", headers=viewer)).status_code == 403


async def test_operator_cannot_manage_operators_or_thresholds(env, operator):
    assert (await env.client.get(f"{API}/operators", headers=operator)).status_code == 403
    resp = await env.client.put(f"{API}/thresholds/host_cpu_percent", headers=operator, json={"value": 70})
    assert resp.status_code == 403


async def test_lockout_after_repeated_failures(env, admin):
    await make_operator(env, admin, "viewer", "lock-me")
    for _ in range(3):
        resp = await env.client.post(f"{API}/auth/login", json={"username": "lock-me", "password": "nope"})
        assert resp.status_code == 401
    resp = await env.client.post(f"{API}/auth/login", json={"username": "lock-me", "password": ADMIN_PASSWORD})
    assert resp.status_code == 401 and "locked" in resp.json()["detail"]
    ops = (await env.client.get(f"{API}/operators", headers=admin)).json()["items"]
    target = next(o for o in ops if o["username"] == "lock-me")
    resp = await env.client.patch(f"{API}/operators/{target['id']}", headers=admin, json={"unlock": True})
    assert resp.status_code == 200
    await login(env.client, "lock-me", ADMIN_PASSWORD)


async def test_role_change_revokes_sessions_immediately(env, admin):
    headers = await make_operator(env, admin, "operator", "demote-me")
    assert (await env.client.get(f"{API}/overview", headers=headers)).status_code == 200
    ops = (await env.client.get(f"{API}/operators", headers=admin)).json()["items"]
    target = next(o for o in ops if o["username"] == "demote-me")
    resp = await env.client.patch(f"{API}/operators/{target['id']}", headers=admin, json={"role": "viewer"})
    assert resp.json()["role"] == "viewer"
    assert (await env.client.get(f"{API}/overview", headers=headers)).status_code == 401


async def test_last_admin_cannot_be_demoted_and_self_deactivation_refused(env, admin):
    me = (await env.client.get(f"{API}/auth/me", headers=admin)).json()
    resp = await env.client.patch(f"{API}/operators/{me['id']}", headers=admin, json={"active": False})
    assert resp.status_code == 400
    resp = await env.client.patch(f"{API}/operators/{me['id']}", headers=admin, json={"role": "viewer"})
    assert resp.status_code == 400 and "at least one active admin" in resp.json()["detail"]


async def test_weak_password_and_duplicate_username(env, admin):
    resp = await env.client.post(f"{API}/operators", headers=admin, json={
        "username": "weakling", "display_name": "W", "role": "viewer", "password": "aaaaaaaaaaaa"})
    assert resp.status_code == 400
    resp = await env.client.post(f"{API}/operators", headers=admin, json={
        "username": "root-admin", "display_name": "dup", "role": "viewer", "password": ADMIN_PASSWORD})
    assert resp.status_code == 409


async def test_cookie_session_needs_csrf_header_for_writes(env, admin):
    await make_operator(env, admin, "operator", "cookie-user")
    resp = await env.client.post(f"{API}/auth/login", json={"username": "cookie-user", "password": ADMIN_PASSWORD})
    assert "myeye_session" in resp.cookies
    assert (await env.client.get(f"{API}/overview")).status_code == 200
    resp = await env.client.post(f"{API}/incidents", json={"title": "cookie incident"})
    assert resp.status_code == 403
    resp = await env.client.post(f"{API}/incidents", json={"title": "cookie incident"},
                                 headers={"X-Requested-With": "myeye"})
    assert resp.status_code == 201
    resp = await env.client.post(f"{API}/auth/logout", headers={"X-Requested-With": "myeye"})
    assert resp.status_code == 200
    env.client.cookies.clear()


async def test_change_own_password_revokes_token(env, admin):
    headers = await make_operator(env, admin, "viewer", "pw-changer")
    resp = await env.client.post(f"{API}/auth/password", headers=headers,
                                 json={"current_password": "wrong-password-x", "new_password": "N3w-password!!"})
    assert resp.status_code == 400
    resp = await env.client.post(f"{API}/auth/password", headers=headers,
                                 json={"current_password": ADMIN_PASSWORD, "new_password": "N3w-password!!"})
    assert resp.status_code == 200
    assert (await env.client.get(f"{API}/auth/me", headers=headers)).status_code == 401
    await login(env.client, "pw-changer", "N3w-password!!")


async def test_roles_listing(env, viewer):
    roles = (await env.client.get(f"{API}/roles", headers=viewer)).json()["items"]
    assert [r["role"] for r in roles] == ["viewer", "operator", "admin"]


async def test_audit_records_logins_and_changes(env, admin):
    items = (await env.client.get(f"{API}/audit", headers=admin, params={"action": "auth.login"})).json()["items"]
    assert any(i["outcome"] == "failure" for i in items)
