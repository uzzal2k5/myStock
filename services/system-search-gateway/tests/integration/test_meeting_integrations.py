import uuid

from app.models.integration_test import ConnectionTest

from ..conftest import API, headers_with

ZOOM = {"account_id": "acc-1", "client_id": "zoom-client", "client_secret": "zoom-secret",
        "user_mapping": "email"}


class FakeConnectors:
    def __init__(self):
        self.calls = []
        self.ok = True

    async def test(self, key, conf, others):
        self.calls.append((key, dict(conf), others))
        report = ConnectionTest()
        report.add(self.ok, "Provider accepted the credentials" if self.ok else "Provider refused the credentials")
        return report


def _use_fake(env) -> FakeConnectors:
    fake = FakeConnectors()
    env.app.state.container.connectors = fake
    return fake


async def _audit(client, headers):
    return (await client.get(f"{API}/audit", headers=headers)).json()["items"]


async def test_only_tenant_admins_manage_meeting_clients(client, env, tenant):
    user = await headers_with(env, tenant["tenant_id"], ["settings:read", "settings:write"])
    assert (await client.get(f"{API}/integrations", headers=user)).status_code == 403
    assert (await client.put(f"{API}/integrations/zoom", headers=user, json={"values": ZOOM})).status_code == 403
    assert (await client.post(f"{API}/integrations/zoom/test", headers=user, json={})).status_code == 403
    # never through the generic settings API, and never readable by Tenant Users
    h = tenant["headers"]
    generic = await client.put(f"{API}/settings/meeting_zoom", headers=h, json={"values": {"enabled": "true"}})
    assert generic.status_code == 403 and "Meeting clients" in generic.json()["detail"]
    assert (await client.get(f"{API}/settings?category=meeting_zoom", headers=user)).status_code == 403
    assert (await client.get(f"{API}/integrations/nope", headers=h)).status_code in (404, 405)
    assert (await client.put(f"{API}/integrations/skype", headers=h, json={"values": {}})).status_code == 404


async def test_save_test_and_enable(client, env, tenant):
    fake = _use_fake(env)
    h = {**tenant["headers"], "X-Forwarded-For": "203.0.113.9"}
    status = (await client.get(f"{API}/integrations", headers=h)).json()
    assert status["directory_method"] is None
    assert [i["key"] for i in status["items"]] == ["teams", "google_meet", "zoom", "slack", "calendar"]
    assert not any(i["enabled"] or i["configured"] for i in status["items"])

    bad = await client.put(f"{API}/integrations/zoom", headers=h, json={"values": {"user_mapping": "phone"}})
    assert bad.status_code == 400
    unknown = await client.put(f"{API}/integrations/zoom", headers=h, json={"values": {"bot_token": "xoxb-1"}})
    assert unknown.status_code == 400

    saved = await client.put(f"{API}/integrations/zoom", headers=h, json={"values": ZOOM})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["test"] is None and body["integration"]["configured"] and not body["integration"]["enabled"]
    assert body["integration"]["values"]["client_secret"] == "********"

    # a test with the secret left blank uses the stored one
    tested = (await client.post(f"{API}/integrations/zoom/test", headers=h,
                                json={"values": {**ZOOM, "client_secret": ""}})).json()
    assert tested["ok"] and fake.calls[-1][1]["client_secret"] == "zoom-secret"

    fake.ok = False
    blocked = await client.put(f"{API}/integrations/zoom", headers=h,
                               json={"values": {"enabled": "true", "client_secret": "********"}})
    assert blocked.status_code == 400 and "refused" in blocked.json()["detail"]
    fake.ok = True
    enabled = (await client.put(f"{API}/integrations/zoom", headers=h, json={"values": {"enabled": "true"}})).json()
    assert enabled["integration"]["enabled"] and enabled["test"]["ok"]

    entries = await _audit(client, h)
    actions = [e["action"] for e in entries if e["category"] == "meeting_zoom"]
    assert actions[:4] == ["integration.updated", "integration.enable_blocked", "integration.tested",
                           "integration.updated"]
    first = [e for e in entries if e["category"] == "meeting_zoom"][-1]
    assert first["changes"]["client_secret"]["to"] == "(secret changed)" and first["source_ip"] == "203.0.113.9"
    assert "zoom-secret" not in str(entries)


async def test_missing_fields_and_directory_group(client, env, tenant):
    fake = _use_fake(env)
    h = tenant["headers"]
    missing = (await client.post(f"{API}/integrations/teams/test", headers=h, json={"values": {}})).json()
    assert not missing["ok"] and "azure_tenant_id" in missing["summary"] and not fake.calls

    slack = {"bot_token": "xoxb-123", "allowed_group_cn": "Meeting-Users"}
    no_dir = (await client.post(f"{API}/integrations/slack/test", headers=h, json={"values": slack})).json()
    assert not no_dir["ok"] and "Active Directory or LDAP" in no_dir["summary"]

    # enable LDAP sign-in through the internal API, as the Identity Service does
    await client.put(
        "/internal/v1/settings/auth_ldap", headers={"X-Internal-Token": "internal-token-for-tests",
                                                    "X-Tenant-ID": str(tenant["tenant_id"])},
        json={"values": {"enabled": "true", "server_uri": "ldaps://ldap.acme.test",
                         "bind_dn_template": "uid={username},dc=acme"}, "remove": [],
              "actor_id": str(uuid.uuid4()), "actor_email": "admin@acme.test"})
    status = (await client.get(f"{API}/integrations", headers=h)).json()
    assert status["directory_method"] == "ldap"
    with_dir = (await client.post(f"{API}/integrations/slack/test", headers=h, json={"values": slack})).json()
    assert with_dir["ok"]


async def test_calendar_uses_the_teams_connection(client, env, tenant):
    fake = _use_fake(env)
    h = tenant["headers"]
    teams = {"azure_tenant_id": "acme.onmicrosoft.com", "client_id": "app", "client_secret": "teams-secret",
             "enabled": "true"}
    assert (await client.put(f"{API}/integrations/teams", headers=h, json={"values": teams})).status_code == 200
    resp = await client.put(f"{API}/integrations/calendar", headers=h,
                            json={"values": {"provider": "microsoft_365", "enabled": "true"}})
    assert resp.status_code == 200, resp.text
    key, conf, others = fake.calls[-1]
    assert key == "calendar" and others["teams"]["client_secret"] == "teams-secret"
    caldav = await client.put(f"{API}/integrations/calendar", headers=h,
                              json={"values": {"provider": "caldav", "enabled": "true"}})
    assert caldav.status_code == 400 and "caldav_url" in caldav.json()["detail"]
    gm = await client.put(f"{API}/integrations/google_meet", headers=h,
                          json={"values": {"service_account_json": "{not json"}})
    assert gm.status_code == 400
