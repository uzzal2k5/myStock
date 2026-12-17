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


SSO = {"auth_sso": {"azure.authorization_endpoint": "https://idp.acme.com/authorize",
                    "azure.token_endpoint": "https://idp.acme.com/token",
                    "azure.userinfo_endpoint": "https://idp.acme.com/userinfo", "azure.client_id": "cid",
                    "azure.client_secret": "secret", "azure.redirect_uri": "https://app.acme.com/cb"}}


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
    calls = []
    monkeypatch.setattr(LdapDirectoryAuthenticator, "_bind",
                        staticmethod(lambda uri, dn, pw, timeout: calls.append((uri, dn)) or pw == "good"))
    auth = LdapDirectoryAuthenticator(Config({"auth_ldap": {
        "server_uri": "ldaps://ldap.acme.com", "bind_dn_template": "uid={username},ou=people,dc=acme,dc=com"}}))
    assert await auth.authenticate(uuid.uuid4(), "ldap", "j.doe@acme.com", "good")
    assert calls[-1] == ("ldaps://ldap.acme.com", "uid=j.doe,ou=people,dc=acme,dc=com")
    assert not await auth.authenticate(uuid.uuid4(), "ldap", "j.doe@acme.com", "")
    assert not await auth.authenticate(uuid.uuid4(), "ldap", "j.doe@acme.com", "bad")


def test_real_bind_failure_returns_false():
    assert LdapDirectoryAuthenticator._bind("ldap://127.0.0.1:1", "uid=x", "pw", 1) is False


async def test_settings_reader():
    reader = IdentitySettingsReader(Config({"auth_ad": {"jit_provision": "true", "default_role_id": "nope"}}))
    assert await reader.jit_settings(uuid.uuid4(), "ad") == (True, None)


class FakeLdapConnection:
    """Stands in for ldap3.Connection: a service account plus a directory of user DNs."""

    directory = {"(userPrincipalName=j.doe@acme.com)": ["CN=John Doe,OU=Staff,DC=acme,DC=local"],
                 "(userPrincipalName=twin@acme.com)": ["CN=A,DC=acme", "CN=B,DC=acme"]}
    passwords = {"CN=svc,DC=acme,DC=local": "svc-pass", "CN=John Doe,OU=Staff,DC=acme,DC=local": "good"}
    searches: list = []

    def __init__(self, server, user, password, receive_timeout):
        self.user, self.password, self.entries = user, password, []

    def bind(self):
        return self.passwords.get(self.user) == self.password

    def search(self, base, search_filter, attributes, size_limit):
        FakeLdapConnection.searches.append((base, search_filter))
        self.entries = [type("Entry", (), {"entry_dn": dn}) for dn in self.directory.get(search_filter, [])]

    def unbind(self):
        pass


async def test_ldap_search_then_bind(monkeypatch):
    import app.services.clients.ldap_client as mod

    monkeypatch.setattr(mod, "Connection", FakeLdapConnection)
    monkeypatch.setattr(mod, "Server", lambda uri, connect_timeout: uri)
    conf = {"server_uri": "ldaps://dc01.acme.local", "bind_dn": "CN=svc,DC=acme,DC=local",
            "bind_password": "svc-pass", "user_search_base": "OU=Staff,DC=acme,DC=local",
            "user_search_filter": "(userPrincipalName={username})", "username_source": "email"}
    auth = LdapDirectoryAuthenticator(Config({"auth_ad": conf}))
    tid = uuid.uuid4()
    assert await auth.authenticate(tid, "ad", "j.doe@acme.com", "good")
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
        await HttpOidcClient(Config({"auth_sso": {**SSO["auth_sso"], "azure.enabled": "false"}})).authorization_url(
            uuid.uuid4(), "azure", "s", "c")
