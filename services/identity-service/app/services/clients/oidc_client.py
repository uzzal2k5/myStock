"""OpenID Connect client (authorization-code flow with PKCE).

Tenant settings category ``auth_sso`` with keys prefixed by the provider name, e.g. for ``azure``:
``azure.authorization_endpoint``, ``azure.token_endpoint``, ``azure.userinfo_endpoint``,
``azure.client_id``, ``azure.client_secret`` (secret), ``azure.redirect_uri``, ``azure.scopes``.
"""

from __future__ import annotations

import uuid
from urllib.parse import urlencode

import httpx
from common_errors import UnauthorizedError, UpstreamServiceError
from dynamic_config import DynamicConfigManager

_REQUIRED = ["authorization_endpoint", "token_endpoint", "userinfo_endpoint", "client_id", "redirect_uri"]


class HttpOidcClient:
    def __init__(self, config: DynamicConfigManager, http: httpx.AsyncClient | None = None):
        self.config = config
        self.http = http

    async def _provider(self, tenant_id: uuid.UUID, provider: str) -> dict[str, str]:
        values = await self.config.get_category(tenant_id, "auth_sso")
        prefix = f"{provider}."
        conf = {k[len(prefix):]: v for k, v in values.items() if k.startswith(prefix)}
        missing = [k for k in _REQUIRED if not conf.get(k)]
        if missing or conf.get("enabled", "true").lower() == "false":
            raise UnauthorizedError(f"SSO provider '{provider}' is not configured for this tenant")
        return conf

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
