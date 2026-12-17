"""Meeting client integrations (Settings → Meeting clients): Microsoft Teams, Google Meet, Zoom,
Slack and a calendar connection, each stored as one Tenant-Administrator-only settings category.

Every integration has the same shape: provider credentials (secrets encrypted, never shown again),
an ``enabled`` flag that is only switched on after a passing connection test, and directory access
rules shared with Settings → Sign-in configuration:

* ``user_mapping`` – how a portal user is matched to their meeting account: by the email address or
  the user principal name (UPN) that Active Directory / LDAP sign-in provides.
* ``allowed_group_cn`` – optional AD/LDAP group whose members may use the integration.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from app.models.setting_rules import (
    Field,
    SettingRuleViolation,
    _bool,
    _email,
    _group_cn,
    _one_of,
    _text,
    _url,
)

INTEGRATION_PREFIX = "meeting_"
_GUID_OR_DOMAIN = re.compile(r"^(?:[0-9a-fA-F-]{36}|[A-Za-z0-9](?:[A-Za-z0-9.\-]*[A-Za-z0-9])?)$")
_SLACK_CHANNEL = re.compile(r"^[#@]?[A-Za-z0-9._\-]{1,80}$")


def _azure_tenant(v: str) -> None:
    if not _GUID_OR_DOMAIN.match(v) or len(v) > 253:
        raise SettingRuleViolation("must be a Microsoft Entra tenant ID (GUID) or domain such as acme.onmicrosoft.com")


def _domain(v: str) -> None:
    if not _GUID_OR_DOMAIN.match(v) or "." not in v or len(v) > 253:
        raise SettingRuleViolation("must be a domain name such as acme.com")


def _service_account(v: str) -> None:
    try:
        data = json.loads(v)
    except ValueError as exc:
        raise SettingRuleViolation("must be the service account's JSON key file") from exc
    if not isinstance(data, dict) or not {"client_email", "private_key"} <= set(data):
        raise SettingRuleViolation("must be a service account JSON key with client_email and private_key")


def _slack_token(v: str) -> None:
    if not v.startswith(("xoxb-", "xoxp-")) or len(v) > 255 or any(c.isspace() for c in v):
        raise SettingRuleViolation("must be a Slack bot (xoxb-) or user (xoxp-) token")


def _slack_channel(v: str) -> None:
    if not _SLACK_CHANNEL.match(v):
        raise SettingRuleViolation("must be a channel name such as #it-meetings or a channel ID")


_ACCESS = {
    "enabled": Field(_bool),
    "user_mapping": Field(_one_of("email", "upn")),
    "allowed_group_cn": Field(_group_cn),
}


@dataclass(frozen=True)
class Integration:
    key: str  # URL name
    title: str
    summary: str
    fields: dict[str, Field]
    required: tuple[str, ...]  # needed before it can be enabled

    @property
    def category(self) -> str:
        return INTEGRATION_PREFIX + self.key

    @property
    def secret_keys(self) -> frozenset[str]:
        return frozenset(k for k, f in self.fields.items() if f.secret)


INTEGRATIONS: dict[str, Integration] = {i.key: i for i in (
    Integration(
        "teams", "Microsoft Teams",
        "Create Teams meetings through Microsoft Graph with an Entra ID app registration "
        "(application permission OnlineMeetings.ReadWrite.All).",
        {**_ACCESS, "azure_tenant_id": Field(_azure_tenant), "client_id": Field(_text(100)),
         "client_secret": Field(_text(1024), True), "default_organizer": Field(_email)},
        ("azure_tenant_id", "client_id", "client_secret")),
    Integration(
        "google_meet", "Google Meet",
        "Create Meet links through Google Calendar with a Workspace service account that has "
        "domain-wide delegation.",
        {**_ACCESS, "service_account_json": Field(_service_account, True), "delegated_admin": Field(_email),
         "workspace_domain": Field(_domain)},
        ("service_account_json", "delegated_admin")),
    Integration(
        "zoom", "Zoom",
        "Create Zoom meetings with a Server-to-Server OAuth app (scope meeting:write:admin).",
        {**_ACCESS, "account_id": Field(_text(100)), "client_id": Field(_text(100)),
         "client_secret": Field(_text(1024), True)},
        ("account_id", "client_id", "client_secret")),
    Integration(
        "slack", "Slack",
        "Post meeting invitations and reminders to Slack with a bot token (scopes chat:write, users:read.email).",
        {**_ACCESS, "bot_token": Field(_slack_token, True), "signing_secret": Field(_text(255), True),
         "default_channel": Field(_slack_channel)},
        ("bot_token",)),
    Integration(
        "calendar", "Calendar",
        "Keep portal meetings in people's calendars: Microsoft 365 or Google Workspace (using the Teams or "
        "Google Meet connection above) or any CalDAV server.",
        {**_ACCESS, "provider": Field(_one_of("microsoft_365", "google_workspace", "caldav")),
         "caldav_url": Field(_url("https")), "username": Field(_text()), "password": Field(_text(1024), True),
         "sync_meetings": Field(_bool)},
        ("provider",)),
)}

INTEGRATION_CATEGORIES = frozenset(i.category for i in INTEGRATIONS.values())
CALENDAR_SOURCES = {"microsoft_365": "teams", "google_workspace": "google_meet"}


def integration_for_category(category: str) -> Integration | None:
    if not category.startswith(INTEGRATION_PREFIX):
        return None
    return INTEGRATIONS.get(category[len(INTEGRATION_PREFIX):])


def missing_for_enable(integration: Integration, values: dict[str, str]) -> list[str]:
    have = {k for k, v in values.items() if v}
    missing = [k for k in integration.required if k not in have]
    if integration.key == "calendar" and values.get("provider") == "caldav":
        missing += [k for k in ("caldav_url", "username", "password") if k not in have]
    return missing
