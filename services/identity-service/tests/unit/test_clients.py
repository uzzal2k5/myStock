import uuid

import httpx
import pytest
from common_errors import UnauthorizedError

from app.services.clients.ldap_client import LdapDirectoryAuthenticator
from app.services.clients.oidc_client import HttpOidcClient
from app.services.clients.settings_reader import IdentitySettingsReader


class Config:
    def __init__(self, values):
        self.values = values

    async def get_category(self, tenant_id, category):
        return self.values.get(category, {})

    async def require_category(self, tenant_id, category, keys):
        values = self.values.get(category, {})
        missing = [k for k in keys if not values.get(k)]
        if missing:
            raise UnauthorizedError("missing")
        return values


SSO = {"auth_sso": {"enabled": "true", "provider": "azure",
                    "authorization_endpoint": "https://idp.acme.com/authorize",
                    "token_endpoint": "https://idp.acme.com/token",
                    "userinfo_endpoint": "https://idp.acme.com/userinfo", "client_id": "cid",
                    "client_secret": "secret", "redirect_uri": "https://app.acme.com/cb"}}


async def test_oidc_authorization_url_and_exchange():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            assert b"code_verifier=v" in request.content
            return httpx.Response(200, json={"access_token": "at"})
        assert request.headers["authorization"] == "Bearer at"
        return httpx.Response(200, json={"email": "J.Doe@acme.com", "email_verified": True})

    client = HttpOidcClient(Config(SSO), httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    url = await client.authorization_url(uuid.uuid4(), "azure", "st", "ch")
    assert url.startswith("https://idp.acme.com/authorize?") and "code_challenge_method=S256" in url
    assert await client.fetch_user_email(uuid.uuid4(), "azure", "code", "v") == "J.Doe@acme.com"


async def test_oidc_failures():
    client = HttpOidcClient(Config(SSO), httpx.AsyncClient(transport=httpx.MockTransport(
        lambda r: httpx.Response(400))))
    with pytest.raises(UnauthorizedError):
        await client.fetch_user_email(uuid.uuid4(), "azure", "code", "v")
    with pytest.raises(UnauthorizedError):
        await HttpOidcClient(Config({})).authorization_url(uuid.uuid4(), "okta", "s", "c")

    def unverified(request):
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "at"})
        return httpx.Response(200, json={"email": "x@acme.com", "email_verified": False})

    client = HttpOidcClient(Config(SSO), httpx.AsyncClient(transport=httpx.MockTransport(unverified)))
    with pytest.raises(UnauthorizedError):
        await client.fetch_user_email(uuid.uuid4(), "azure", "code", "v")


async def test_ldap_authenticator(monkeypatch):
    monkeypatch.setattr(LdapDirectoryAuthenticator, "_server", staticmethod(lambda uri, timeout: uri))
    monkeypatch.setattr(LdapDirectoryAuthenticator, "_connection", staticmethod(FakeLdapConnection))
    FakeLdapConnection.passwords["uid=j.doe,ou=people,dc=acme,dc=com"] = "good"
    auth = LdapDirectoryAuthenticator(Config({"auth_ldap": {
        "enabled": "true", "server_uri": "ldaps://ldap.acme.com",
        "bind_dn_template": "uid={username},ou=people,dc=acme,dc=com"}}))
    ident = await auth.authenticate(uuid.uuid4(), "ldap", "j.doe@acme.com", "good")
    assert ident.dn == "uid=j.doe,ou=people,dc=acme,dc=com" and ident.groups == frozenset()
    assert await auth.authenticate(uuid.uuid4(), "ldap", "j.doe@acme.com", "") is None
    assert await auth.authenticate(uuid.uuid4(), "ldap", "j.doe@acme.com", "bad") is None
    # UPN template refuses unsafe usernames
    upn = LdapDirectoryAuthenticator(Config({"auth_ad": {
        "enabled": "true", "server_uri": "ldaps://dc", "bind_dn_template": "{username}@acme.local"}}))
    assert await upn.authenticate(uuid.uuid4(), "ad", "a(b@acme.com", "good") is None
    # neither a template nor a service account
    assert LdapDirectoryAuthenticator(Config({})).verify({"server_uri": "ldaps://x"}, "ldap", "a@b.c", "pw") is None


def test_real_bind_failure_returns_none():
    auth = LdapDirectoryAuthenticator(Config({}))
    conf = {"server_uri": "ldap://127.0.0.1:1", "bind_dn_template": "uid={username},dc=x", "connect_timeout": "1"}
    assert auth.verify(conf, "ldap", "x@y.z", "pw") is None
    report = auth.test(conf, "ldap")
    assert not report.ok and "Could not reach" in report.summary


async def test_settings_reader():
    reader = IdentitySettingsReader(Config({"auth_ad": {"enabled": "true", "server_uri": "ldaps://x"}}))
    assert (await reader.method_settings(uuid.uuid4(), "ad"))["server_uri"] == "ldaps://x"


class FakeLdapConnection:
    """Stands in for ldap3.Connection: a service account plus a directory of user DNs."""

    JOHN = "CN=John Doe,OU=Staff,DC=acme,DC=local"
    directory = {"(userPrincipalName=j.doe@acme.com)": [JOHN],
                 "(userPrincipalName=twin@acme.com)": ["CN=A,DC=acme", "CN=B,DC=acme"],
                 "(objectClass=*)": ["OU=Staff,DC=acme,DC=local"],
                 "(cn=IT-Portal-Users)": ["CN=IT-Portal-Users,OU=Groups,DC=acme,DC=local"],
                 f"(member:1.2.840.113556.1.4.1941:={JOHN})": ["CN=Nested-Admins,OU=Groups,DC=acme,DC=local"]}
    member_of = {JOHN: ["CN=IT-Portal-Users,OU=Groups,DC=acme,DC=local", "OU=NotAGroup,DC=acme"]}
    passwords = {"CN=svc,DC=acme,DC=local": "svc-pass", JOHN: "good"}
    searches: list = []
    reachable = True

    def __init__(self, server, user, password, timeout):
        self.user, self.password, self.entries = user, password, []

    def open(self):
        if not FakeLdapConnection.reachable:
            from ldap3.core.exceptions import LDAPSocketOpenError
            raise LDAPSocketOpenError("down")

    def bind(self):
        return self.passwords.get(self.user) == self.password

    def search(self, base, search_filter, attributes, size_limit=0, search_scope=None):
        FakeLdapConnection.searches.append((base, search_filter))
        self.entries = [type("Entry", (), {"entry_dn": dn, "entry_attributes_as_dict": {
            "memberOf": self.member_of.get(dn, [])}}) for dn in self.directory.get(search_filter, [])]

    def unbind(self):
        pass


async def test_ldap_search_then_bind(monkeypatch):
    import app.services.clients.ldap_client as mod

    monkeypatch.setattr(mod.LdapDirectoryAuthenticator, "_connection", staticmethod(FakeLdapConnection))
    monkeypatch.setattr(mod.LdapDirectoryAuthenticator, "_server", staticmethod(lambda uri, timeout: uri))
    conf = {"enabled": "true", "server_uri": "ldaps://dc01.acme.local", "bind_dn": "CN=svc,DC=acme,DC=local",
            "bind_password": "svc-pass", "user_search_base": "OU=Staff,DC=acme,DC=local",
            "user_search_filter": "(userPrincipalName={username})", "username_source": "email"}
    auth = LdapDirectoryAuthenticator(Config({"auth_ad": conf}))
    tid = uuid.uuid4()
    ident = await auth.authenticate(tid, "ad", "j.doe@acme.com", "good")
    assert ident.dn == FakeLdapConnection.JOHN and ident.groups == {"it-portal-users"}
    # nested AD groups through the group search base
    nested = LdapDirectoryAuthenticator(Config({"auth_ad": {**conf, "group_search_base": "OU=Groups,DC=acme,DC=local"}}))
    assert (await nested.authenticate(tid, "ad", "j.doe@acme.com", "good")).groups == {
        "it-portal-users", "nested-admins"}
    assert not await auth.authenticate(tid, "ad", "j.doe@acme.com", "wrong")
    assert not await auth.authenticate(tid, "ad", "nobody@acme.com", "good")  # no entry
    assert not await auth.authenticate(tid, "ad", "twin@acme.com", "good")  # ambiguous
    # filter injection is escaped before it reaches the directory
    await auth.authenticate(tid, "ad", "*)(cn=*@acme.com", "x")
    assert FakeLdapConnection.searches[-1][1] == "(userPrincipalName=\\2a\\29\\28cn=\\2a@acme.com)"
    # wrong service password, disabled provider, nothing configured
    assert not await LdapDirectoryAuthenticator(Config({"auth_ad": {**conf, "bind_password": "x"}})).authenticate(
        tid, "ad", "j.doe@acme.com", "good")
    assert not await LdapDirectoryAuthenticator(Config({"auth_ad": {**conf, "enabled": "false"}})).authenticate(
        tid, "ad", "j.doe@acme.com", "good")
    assert not await LdapDirectoryAuthenticator(Config({"auth_ad": {"server_uri": "ldaps://x"}})).authenticate(
        tid, "ad", "j.doe@acme.com", "good")


async def test_disabled_sso_provider_is_not_offered():
    with pytest.raises(UnauthorizedError):
        await HttpOidcClient(Config({"auth_sso": {**SSO["auth_sso"], "enabled": "false"}})).authorization_url(
            uuid.uuid4(), "azure", "s", "c")


def test_directory_connection_test(monkeypatch):
    import app.services.clients.ldap_client as mod

    monkeypatch.setattr(mod.LdapDirectoryAuthenticator, "_connection", staticmethod(FakeLdapConnection))
    monkeypatch.setattr(mod.LdapDirectoryAuthenticator, "_server", staticmethod(lambda uri, timeout: uri))
    auth = LdapDirectoryAuthenticator(Config({}))
    conf = {"server_uri": "ldaps://dc01.acme.local", "bind_dn": "CN=svc,DC=acme,DC=local",
            "bind_password": "svc-pass", "user_search_base": "OU=Staff,DC=acme,DC=local",
            "user_search_filter": "(userPrincipalName={username})", "username_source": "email",
            "allowed_group_cn": "IT-Portal-Users"}
    report = auth.test(conf, "ad", "j.doe@acme.com", "good")
    assert report.ok, report.steps
    assert any("it-portal-users" in s.message for s in report.steps)
    # admin group missing, test user wrong password
    bad = auth.test({**conf, "admin_group_cn": "Ghosts"}, "ad", "j.doe@acme.com", "nope")
    assert not bad.ok and "'Ghosts' was not found" in bad.summary
    assert any("could not sign in" in s.message for s in bad.steps)
    # wrong service password stops early
    svc = auth.test({**conf, "bind_password": "x"}, "ad")
    assert not svc.ok and "Service account was rejected" in svc.summary
    # direct bind without a test user still passes with a hint
    direct = auth.test({"server_uri": "ldaps://x", "bind_dn_template": "{username}@acme.local"}, "ad")
    assert direct.ok and "test user" in direct.steps[-1].message
    assert not auth.test({}, "ad").ok
    FakeLdapConnection.reachable = False
    try:
        assert "Could not reach" in auth.test(conf, "ad").summary
    finally:
        FakeLdapConnection.reachable = True


def test_group_helpers():
    from app.services.clients.ldap_client import domain_root, group_cn

    assert group_cn("CN=Admins,OU=G,DC=a") == "admins"
    assert group_cn("OU=G,DC=a") is None and group_cn("not a dn") is None
    assert domain_root("OU=Staff,DC=acme,DC=local") == "DC=acme,DC=local"


async def test_oidc_connection_test():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            if b"client_secret=wrong" in request.content:
                return httpx.Response(400, json={"error": "invalid_client"})
            if b"client_secret=boom" in request.content:
                return httpx.Response(503)
            return httpx.Response(400, json={"error": "invalid_grant"})
        if "down" in request.url.host:
            raise httpx.ConnectError("down")
        return httpx.Response(405)

    client = HttpOidcClient(Config({}), httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    conf = SSO["auth_sso"]
    assert (await client.test(conf)).ok
    assert "rejected the client" in (await client.test({**conf, "client_secret": "wrong"})).summary
    assert "HTTP 503" in (await client.test({**conf, "client_secret": "boom"})).summary
    down = await client.test({**conf, "userinfo_endpoint": "https://down.acme.com/u"})
    assert not down.ok and "could not be reached" in down.summary
    assert "Missing" in (await client.test({})).summary


async def test_settings_reader_active_method():
    reader = IdentitySettingsReader(Config({"auth_ldap": {"enabled": "true"}, "auth_ad": {"enabled": "false"}}))
    assert await reader.active_method(uuid.uuid4()) == "ldap"
    assert await IdentitySettingsReader(Config({})).active_method(uuid.uuid4()) is None


async def test_settings_writer():
    from common_errors import BadRequestError, UpstreamServiceError

    from app.services.clients.settings_writer import HttpSettingsWriter

    seen = []

    def handler(request):
        seen.append(request)
        body = request.content
        if b"bad" in body:
            return httpx.Response(400, json={"detail": "Fill in server_uri"})
        if b"err" in body:
            return httpx.Response(500)
        return httpx.Response(200, json={})

    w = HttpSettingsWriter("http://sys/", "tok", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    tid, uid = uuid.uuid4(), uuid.uuid4()
    await w.save_signin(tid, "auth_ad", {"enabled": "true"}, [], uid, "a@b.c")
    assert seen[0].url.path == "/internal/v1/settings/auth_ad" and seen[0].headers["x-internal-token"] == "tok"
    with pytest.raises(BadRequestError, match="server_uri"):
        await w.save_signin(tid, "auth_ad", {"x": "bad"}, [], uid, None)
    with pytest.raises(UpstreamServiceError):
        await w.save_signin(tid, "auth_ad", {"x": "err"}, [], uid, None)

    def down(request):
        raise httpx.ConnectError("down")

    with pytest.raises(UpstreamServiceError):
        await HttpSettingsWriter("http://sys", "t", httpx.AsyncClient(transport=httpx.MockTransport(down))
                                 ).save_signin(tid, "auth_ad", {}, [], uid, None)
