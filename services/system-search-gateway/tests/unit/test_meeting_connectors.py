import json

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.services.clients.meeting_connectors import MeetingConnectors

ENDPOINTS = {"microsoft_login": "https://login.test", "google_token": "https://google.test/token",
             "zoom_oauth": "https://zoom.test/oauth/token", "slack_api": "https://slack.test/api"}
TEAMS = {"azure_tenant_id": "acme.onmicrosoft.com", "client_id": "app", "client_secret": "s"}


def connectors(handler, **kw) -> MeetingConnectors:
    return MeetingConnectors(ENDPOINTS, 5, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)), **kw)


def _key() -> tuple[str, rsa.RSAPrivateKey]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    return pem, key


async def test_teams_token_and_refusal():
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        body = dict(x.split("=") for x in request.content.decode().split("&"))
        if body["client_secret"] == "s":
            return httpx.Response(200, json={"access_token": "t"})
        return httpx.Response(401, json={"error": "invalid_client", "error_description": "AADSTS7000215: bad"})

    ok = await connectors(handler).test("teams", TEAMS, {})
    assert ok.ok and str(seen[0].url) == "https://login.test/acme.onmicrosoft.com/oauth2/v2.0/token"
    bad = await connectors(handler).test("teams", {**TEAMS, "client_secret": "x"}, {})
    assert not bad.ok and "AADSTS7000215" in bad.summary


async def test_google_service_account_jwt():
    pem, key = _key()

    def handler(request: httpx.Request):
        assertion = dict(x.split("=") for x in request.content.decode().split("&"))["assertion"]
        claims = jwt.decode(assertion, key.public_key(), algorithms=["RS256"], audience="https://google.test/token")
        assert claims["sub"] == "admin@acme.com" and claims["iss"] == "svc@acme.iam"
        return httpx.Response(200, json={"access_token": "t"})

    conf = {"service_account_json": json.dumps({"client_email": "svc@acme.iam", "private_key": pem}),
            "delegated_admin": "admin@acme.com"}
    report = await connectors(handler).test("google_meet", conf, {})
    assert report.ok and len(report.steps) == 2
    broken = await connectors(handler).test("google_meet", {**conf, "service_account_json": json.dumps(
        {"client_email": "svc@acme.iam", "private_key": "not a key"})}, {})
    assert not broken.ok and "private key" in broken.summary

    refused = await connectors(lambda r: httpx.Response(400, json={"error": "unauthorized_client"})).test(
        "google_meet", conf, {})
    assert not refused.ok and "domain-wide delegation" in refused.summary


async def test_zoom_scope_check_and_slack():
    zoom = {"account_id": "acc", "client_id": "c", "client_secret": "s"}
    ok = await connectors(lambda r: httpx.Response(200, json={"access_token": "t", "scope": "meeting:write:admin"})
                          ).test("zoom", zoom, {})
    assert ok.ok
    no_scope = await connectors(lambda r: httpx.Response(200, json={"access_token": "t", "scope": "user:read"})
                                ).test("zoom", zoom, {})
    assert not no_scope.ok and "meeting:write" in no_scope.summary
    denied = await connectors(lambda r: httpx.Response(401, json={"reason": "Invalid client_id or client_secret"})
                              ).test("zoom", zoom, {})
    assert "Invalid client_id" in denied.summary

    slack_ok = await connectors(lambda r: httpx.Response(200, json={"ok": True, "team": "Acme", "user": "mystock"})
                                ).test("slack", {"bot_token": "xoxb-1"}, {})
    assert slack_ok.ok and "Acme" in slack_ok.summary + slack_ok.steps[0].message
    slack_bad = await connectors(lambda r: httpx.Response(200, json={"ok": False, "error": "invalid_auth"})
                                 ).test("slack", {"bot_token": "xoxb-1"}, {})
    assert not slack_bad.ok and "invalid_auth" in slack_bad.summary


async def test_calendar_sources_and_caldav():
    teams = connectors(lambda r: httpx.Response(200, json={"access_token": "t"}))
    off = await teams.test("calendar", {"provider": "microsoft_365"}, {"teams": {**TEAMS, "enabled": "false"}})
    assert not off.ok and "Enable the Microsoft Teams" in off.summary
    on = await teams.test("calendar", {"provider": "microsoft_365"}, {"teams": {**TEAMS, "enabled": "true"}})
    assert on.ok and len(on.steps) == 2

    caldav = {"provider": "caldav", "caldav_url": "https://dav.test/cal/", "username": "u", "password": "p"}

    def dav(request: httpx.Request):
        assert request.method == "PROPFIND" and request.headers["Depth"] == "0"
        return httpx.Response(207 if request.headers["Authorization"].startswith("Basic dTpw") else 401)

    assert (await connectors(dav, allow_private_hosts=True).test("calendar", caldav, {})).ok
    wrong = await connectors(dav, allow_private_hosts=True).test("calendar", {**caldav, "password": "x"}, {})
    assert "refused the username" in wrong.summary
    moved = await connectors(lambda r: httpx.Response(404), allow_private_hosts=True).test("calendar", caldav, {})
    assert "HTTP 404" in moved.summary
    internal = await connectors(dav).test("calendar", {**caldav, "caldav_url": "https://127.0.0.1/cal"}, {})
    assert not internal.ok and "internal address" in internal.summary
    unknown = await connectors(dav).test("calendar", {**caldav, "caldav_url": "https://nonexistent.invalid/"}, {})
    assert "could not be resolved" in unknown.summary


async def test_network_failures_are_reported():
    def timeout(request):
        raise httpx.ConnectTimeout("slow", request=request)

    def down(request):
        raise httpx.ConnectError("refused", request=request)

    assert "did not answer" in (await connectors(timeout).test("slack", {"bot_token": "xoxb-1"}, {})).summary
    assert "Could not reach Zoom" in (await connectors(down).test(
        "zoom", {"account_id": "a", "client_id": "c", "client_secret": "s"}, {})).summary
    plain = await connectors(lambda r: httpx.Response(502, text="bad gateway")).test("teams", TEAMS, {})
    assert "HTTP 502" in plain.summary
