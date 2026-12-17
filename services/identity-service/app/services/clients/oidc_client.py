"""OpenID Connect client (authorization-code flow with PKCE).

Tenant settings category ``auth_sso`` (one provider per tenant): ``enabled``, ``provider`` (the
name used in the sign-in URL, e.g. ``azure``), ``authorization_endpoint``, ``token_endpoint``,
``userinfo_endpoint``, ``client_id``, ``client_secret`` (secret), ``redirect_uri``, ``scopes``.
"""

from __future__ import annotations

import uuid
from urllib.parse import urlencode

import httpx
from common_errors import UnauthorizedError, UpstreamServiceError
from dynamic_config import DynamicConfigManager

from app.models.sign_in import ConnectionTest

_REQUIRED = ["authorization_endpoint", "token_endpoint", "userinfo_endpoint", "client_id", "redirect_uri"]


class HttpOidcClient:
    def __init__(self, config: DynamicConfigManager, http: httpx.AsyncClient | None = None):
        self.config = config
        self.http = http

    async def _provider(self, tenant_id: uuid.UUID, provider: str) -> dict[str, str]:
        conf = await self.config.get_category(tenant_id, "auth_sso")
        missing = [k for k in _REQUIRED if not conf.get(k)]
        if (missing or conf.get("enabled", "false").lower() != "true"
                or (conf.get("provider") or "").lower() != provider.lower()):
            raise UnauthorizedError(f"SSO provider '{provider}' is not enabled for this tenant")
        return conf

    def _client(self) -> httpx.AsyncClient:
        return self.http or httpx.AsyncClient(timeout=10.0)

    async def test(self, conf: dict[str, str]) -> ConnectionTest:
        """Reach each endpoint, then present the client credentials to the token endpoint with a
        dummy code: an ``invalid_client`` answer means the client ID or secret is wrong."""
        report = ConnectionTest()
        missing = [k for k in [*_REQUIRED, "client_secret"] if not conf.get(k)]
        if missing:
            report.add(False, "Missing: " + ", ".join(missing))
            return report
        client = self._client()
        try:
            for key, label in (("authorization_endpoint", "Authorization endpoint"),
                               ("token_endpoint", "Token endpoint"), ("userinfo_endpoint", "User info endpoint")):
                try:
                    resp = await client.get(conf[key], follow_redirects=False)
                    report.add(resp.status_code < 500, f"{label} answered (HTTP {resp.status_code})")
                except httpx.HTTPError as exc:
                    report.add(False, f"{label} could not be reached: {exc.__class__.__name__}")
            if not report.ok:
                return report
            try:
                resp = await client.post(conf["token_endpoint"], data={
                    "grant_type": "authorization_code", "code": "mystock-connection-test",
                    "redirect_uri": conf["redirect_uri"], "client_id": conf["client_id"],
                    "client_secret": conf["client_secret"]})
            except httpx.HTTPError as exc:
                report.add(False, f"Token endpoint could not be reached: {exc.__class__.__name__}")
                return report
            try:
                error = (resp.json() or {}).get("error", "")
            except ValueError:
                error = ""
            if error in ("invalid_client", "unauthorized_client") or resp.status_code == 401:
                report.add(False, "The provider rejected the client ID or client secret")
            elif resp.status_code >= 500:
                report.add(False, f"Token endpoint failed (HTTP {resp.status_code})")
            else:
                report.add(True, "Client ID and secret accepted by the provider")
        finally:
            if self.http is None:
                await client.aclose()
        return report

    async def authorization_url(self, tenant_id: uuid.UUID, provider: str, state: str, code_challenge: str) -> str:
        conf = await self._provider(tenant_id, provider)
        query = urlencode({
            "response_type": "code",
            "client_id": conf["client_id"],
            "redirect_uri": conf["redirect_uri"],
            "scope": conf.get("scopes", "openid email profile"),
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        })
        return f"{conf['authorization_endpoint']}?{query}"

    async def fetch_user_email(self, tenant_id: uuid.UUID, provider: str, code: str, code_verifier: str) -> str:
        conf = await self._provider(tenant_id, provider)
        client = self.http or httpx.AsyncClient(timeout=10.0)
        try:
            token_resp = await client.post(conf["token_endpoint"], data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": conf["redirect_uri"],
                "client_id": conf["client_id"],
                "client_secret": conf.get("client_secret", ""),
                "code_verifier": code_verifier,
            })
            if token_resp.status_code != 200:
                raise UnauthorizedError("SSO code exchange failed")
            access_token = token_resp.json().get("access_token")
            info_resp = await client.get(conf["userinfo_endpoint"],
                                         headers={"Authorization": f"Bearer {access_token}"})
            if info_resp.status_code != 200:
                raise UnauthorizedError("SSO userinfo request failed")
            info = info_resp.json()
        except httpx.HTTPError as exc:
            raise UpstreamServiceError("SSO identity provider unreachable") from exc
        finally:
            if self.http is None:
                await client.aclose()
        email = info.get("email")
        if not email or info.get("email_verified") is False:
            raise UnauthorizedError("SSO identity has no verified email")
        return email
