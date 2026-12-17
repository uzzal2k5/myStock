"""Connection tests for meeting client integrations. Each test signs in to the provider with the
saved (or just-typed) credentials and reports every step, without creating anything.

* Microsoft Teams: OAuth 2.0 client-credentials token from Microsoft Entra ID for Microsoft Graph.
* Google Meet: service-account JWT (domain-wide delegation) exchanged for a Calendar token.
* Zoom: Server-to-Server OAuth account-credentials token.
* Slack: ``auth.test`` with the bot token.
* Calendar: CalDAV ``PROPFIND`` (Microsoft 365 / Google Workspace reuse the Teams / Meet test).

Provider endpoints come from the gateway's settings, so tests and private clouds can point elsewhere.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
import time
from typing import Awaitable, Callable
from urllib.parse import urlparse

import httpx
import jwt

from app.models.meeting_integrations import CALENDAR_SOURCES, INTEGRATIONS
from app.models.integration_test import ConnectionTest

GOOGLE_CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar"  # hardcoding: allow (OAuth scope name)
GRAPH_SCOPE = "https://graph.microsoft.com/.default"  # hardcoding: allow (OAuth scope name)


class MeetingConnectors:
    def __init__(self, endpoints: dict[str, str], timeout: float = 10.0, http: httpx.AsyncClient | None = None,
                 allow_private_hosts: bool = False):
        self.endpoints = endpoints
        self.timeout = timeout
        self.http = http
        self.allow_private_hosts = allow_private_hosts

    async def test(self, key: str, conf: dict[str, str], others: dict[str, dict[str, str]]) -> ConnectionTest:
        tests: dict[str, Callable[[dict[str, str], ConnectionTest], Awaitable[None]]] = {
            "teams": self._teams, "google_meet": self._google, "zoom": self._zoom, "slack": self._slack,
        }
        report = ConnectionTest()
        try:
            if key == "calendar":
                await self._calendar(conf, others, report)
            else:
                await tests[key](conf, report)
        except httpx.TimeoutException:
            report.add(False, f"{INTEGRATIONS[key].title} did not answer within {self.timeout:g} seconds")
        except httpx.HTTPError as exc:
            report.add(False, f"Could not reach {INTEGRATIONS[key].title}: {type(exc).__name__}")
        return report

    async def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        if self.http is not None:
            return await self.http.request(method, url, timeout=self.timeout, **kwargs)
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            return await client.request(method, url, **kwargs)

    @staticmethod
    def _error(resp: httpx.Response) -> str:
        try:
            body = resp.json()
        except ValueError:
            return f"HTTP {resp.status_code}"
        if isinstance(body, dict):
            text = body.get("error_description") or body.get("reason") or body.get("error") or body.get("message")
            if text:
                return f"HTTP {resp.status_code}: {str(text).splitlines()[0][:200]}"
        return f"HTTP {resp.status_code}"

    # ---- providers --------------------------------------------------------------------------
    async def _teams(self, conf: dict[str, str], report: ConnectionTest) -> None:
        url = f"{self.endpoints['microsoft_login']}/{conf['azure_tenant_id']}/oauth2/v2.0/token"
        resp = await self._request("POST", url, data={
            "grant_type": "client_credentials", "client_id": conf["client_id"],
            "client_secret": conf["client_secret"], "scope": GRAPH_SCOPE})
        if resp.status_code == 200 and resp.json().get("access_token"):
            report.add(True, "Microsoft Entra ID issued a Microsoft Graph token for the app registration")
        else:
            report.add(False, f"Microsoft Entra ID refused the app credentials ({self._error(resp)})")

    async def _google(self, conf: dict[str, str], report: ConnectionTest) -> None:
        key = json.loads(conf["service_account_json"])
        now = int(time.time())
        try:
            assertion = jwt.encode({"iss": key["client_email"], "sub": conf["delegated_admin"],
                                    "scope": GOOGLE_CALENDAR_SCOPE, "aud": self.endpoints["google_token"],
                                    "iat": now, "exp": now + 300}, key["private_key"], algorithm="RS256")
        except (ValueError, TypeError, jwt.PyJWTError):
            report.add(False, "The service account's private key could not be read")
            return
        report.add(True, f"Service account key loaded ({key['client_email']})")
        resp = await self._request("POST", self.endpoints["google_token"], data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion})
        if resp.status_code == 200 and resp.json().get("access_token"):
            report.add(True, f"Google issued a Calendar token acting as {conf['delegated_admin']}")
        else:
            report.add(False, "Google refused the token request; check domain-wide delegation for the "
                              f"Calendar scope ({self._error(resp)})")

    async def _zoom(self, conf: dict[str, str], report: ConnectionTest) -> None:
        resp = await self._request("POST", self.endpoints["zoom_oauth"],
                                   params={"grant_type": "account_credentials", "account_id": conf["account_id"]},
                                   auth=(conf["client_id"], conf["client_secret"]))
        if resp.status_code == 200 and resp.json().get("access_token"):
            scopes = resp.json().get("scope", "")
            report.add(True, "Zoom issued a Server-to-Server OAuth token")
            if scopes and "meeting:write" not in scopes:
                report.add(False, "The Zoom app has no meeting:write scope, so it cannot create meetings")
        else:
            report.add(False, f"Zoom refused the app credentials ({self._error(resp)})")

    async def _slack(self, conf: dict[str, str], report: ConnectionTest) -> None:
        resp = await self._request("POST", f"{self.endpoints['slack_api']}/auth.test",
                                   headers={"Authorization": f"Bearer {conf['bot_token']}"})
        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        if resp.status_code == 200 and body.get("ok"):
            report.add(True, f"Slack accepted the token for workspace {body.get('team', '?')} "
                             f"as {body.get('user', 'the bot')}")
        else:
            report.add(False, f"Slack refused the token ({body.get('error') or self._error(resp)})")

    async def _calendar(self, conf: dict[str, str], others: dict[str, dict[str, str]],
                        report: ConnectionTest) -> None:
        provider = conf.get("provider", "")
        if provider in CALENDAR_SOURCES:
            source = CALENDAR_SOURCES[provider]
            other = others.get(source, {})
            title = INTEGRATIONS[source].title
            if other.get("enabled", "false").lower() != "true":
                report.add(False, f"Enable the {title} integration first: the calendar uses its connection")
                return
            report.add(True, f"Uses the {title} connection")
            await (self._teams if source == "teams" else self._google)(other, report)
            return
        url = conf["caldav_url"]
        if not await self._public_host(url, report):
            return
        resp = await self._request("PROPFIND", url, auth=(conf["username"], conf["password"]),
                                   headers={"Depth": "0", "Content-Type": "application/xml"})
        if resp.status_code in (200, 207):
            report.add(True, "The CalDAV server accepted the account")
        elif resp.status_code in (401, 403):
            report.add(False, f"The CalDAV server refused the username or password (HTTP {resp.status_code})")
        else:
            report.add(False, f"The CalDAV server answered HTTP {resp.status_code}; check the URL")

    async def _public_host(self, url: str, report: ConnectionTest) -> bool:
        """Refuse internal addresses, so the test cannot be used to probe the platform's own network."""
        if self.allow_private_hosts:
            return True
        host = urlparse(url).hostname or ""
        try:
            infos = await asyncio.to_thread(socket.getaddrinfo, host, None)
        except OSError:
            return report.add(False, f"{host} could not be resolved")
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return report.add(False, f"{host} is an internal address; use the server's public HTTPS URL")
        return True
