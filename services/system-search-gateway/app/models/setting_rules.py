"""Validation rules for dynamic tenant settings.

Some categories hold tenant-wide security or delivery configuration and are reserved for Tenant
Administrators (``ADMIN_CATEGORIES``): Microsoft AD, LDAP, SSO, the tenant's global SMTP server and
the shared IMAP mailbox. Those categories also have a fixed set of keys with typed validation, so a
typo cannot silently disable sign-in or mail.

Per-user SMTP overrides live in the category ``user_smtp.<user_id>`` and are written only through
``/api/v1/system/me/smtp`` by the user themself, when the tenant allows it
(``smtp.allow_user_override = true``).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlparse

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.\-]{0,99}$")
SECRET_HINTS = ("password", "secret", "token", "api_key", "private_key", "client_secret")
MASK = "********"

USER_SMTP_PREFIX = "user_smtp."
ADMIN_CATEGORIES = frozenset({"auth_ad", "auth_ldap", "auth_sso", "smtp", "imap"})

# Well-known categories consumed by services (documentation + validation hints). * = secret.
KNOWN_CATEGORIES = {
    "storage_paths": "Absolute directories, e.g. email_attachments_dir, procurement_quotes_dir",
    "smtp": "Tenant Administrators only. host, port, username, password*, security (starttls|ssl|none), "
            "from_address, from_name, reply_to, allow_user_override (true|false)",
    "imap": "Tenant Administrators only. host, port, username, password*, security (ssl|starttls|none), mailbox",
    "auth_ad": "Tenant Administrators only. enabled, server_uri, bind_dn_template or bind_dn + bind_password* + "
               "user_search_base + user_search_filter, username_source, connect_timeout, jit_provision, "
               "default_role_id",
    "auth_ldap": "Tenant Administrators only. Same keys as auth_ad",
    "auth_sso": "Tenant Administrators only. <provider>.enabled, .display_name, .authorization_endpoint, "
                ".token_endpoint, .userinfo_endpoint, .client_id, .client_secret*, .redirect_uri, .scopes",
    "alerts": "expiry_warning_days, notification_emails",
    "urls": "External URLs used by the tenant (portal_url, ...)",
}


class SettingRuleViolation(ValueError):
    pass


# ---- typed field validators --------------------------------------------------------------------
_HOST_RE = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.\-]*[A-Za-z0-9])?$")
_EMAIL_RE = re.compile(r"^[^@\s<>\"',;]+@[A-Za-z0-9](?:[A-Za-z0-9.\-]*[A-Za-z0-9])?$")
_PROVIDER_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,39}$")


def _host(v: str) -> None:
    if not _HOST_RE.match(v):
        raise SettingRuleViolation("must be a host name or IP address")


def _port(v: str) -> None:
    if not v.isdigit() or not 1 <= int(v) <= 65535:
        raise SettingRuleViolation("must be a port number between 1 and 65535")


def _bool(v: str) -> None:
    if v.lower() not in ("true", "false"):
        raise SettingRuleViolation("must be true or false")


def _email(v: str) -> None:
    if len(v) > 254 or not _EMAIL_RE.match(v):
        raise SettingRuleViolation("must be an email address")


def _one_of(*options: str) -> Callable[[str], None]:
    def check(v: str) -> None:
        if v.lower() not in options:
            raise SettingRuleViolation("must be one of: " + ", ".join(options))
    return check


def _int_range(lo: int, hi: int) -> Callable[[str], None]:
    def check(v: str) -> None:
        if not v.isdigit() or not lo <= int(v) <= hi:
            raise SettingRuleViolation(f"must be a whole number from {lo} to {hi}")
    return check


def _uuid(v: str) -> None:
    try:
        uuid.UUID(v)
    except ValueError as exc:
        raise SettingRuleViolation("must be a role ID") from exc


def _url(*schemes: str) -> Callable[[str], None]:
    def check(v: str) -> None:
        parsed = urlparse(v)
        if parsed.scheme not in schemes or not parsed.netloc:
            raise SettingRuleViolation("must be an absolute " + "/".join(schemes) + " URL")
    return check


def _dn_template(v: str) -> None:
    if "{username}" not in v or v.count("{") != 1 or v.count("}") != 1:
        raise SettingRuleViolation("must contain {username} exactly once, e.g. uid={username},ou=people,dc=acme,dc=com "
                                   "or {username}@corp.acme.com")


def _search_filter(v: str) -> None:
    if "{username}" not in v or not (v.startswith("(") and v.endswith(")")):
        raise SettingRuleViolation("must be an LDAP filter containing {username}, e.g. (sAMAccountName={username})")


def _text(max_len: int = 255) -> Callable[[str], None]:
    def check(v: str) -> None:
        if len(v) > max_len or any(c in v for c in "\r\n\x00"):
            raise SettingRuleViolation(f"must be a single line of at most {max_len} characters")
    return check


@dataclass(frozen=True)
class Field:
    check: Callable[[str], None]
    secret: bool = False


_SMTP = {
    "host": Field(_host), "port": Field(_port), "username": Field(_text()), "password": Field(_text(1024), True),
    "security": Field(_one_of("starttls", "ssl", "none")), "from_address": Field(_email),
    "from_name": Field(_text(100)), "reply_to": Field(_email), "allow_user_override": Field(_bool),
}
_IMAP = {
    "host": Field(_host), "port": Field(_port), "username": Field(_text()), "password": Field(_text(1024), True),
    "security": Field(_one_of("ssl", "starttls", "none")), "mailbox": Field(_text(100)),
}
_DIRECTORY = {
    "enabled": Field(_bool), "server_uri": Field(_url("ldap", "ldaps")), "bind_dn_template": Field(_dn_template),
    "bind_dn": Field(_text(512)), "bind_password": Field(_text(1024), True), "user_search_base": Field(_text(512)),
    "user_search_filter": Field(_search_filter), "username_source": Field(_one_of("local_part", "email")),
    "connect_timeout": Field(_int_range(1, 60)), "jit_provision": Field(_bool), "default_role_id": Field(_uuid),
}
_SSO_PROVIDER = {
    "enabled": Field(_bool), "display_name": Field(_text(60)), "authorization_endpoint": Field(_url("https", "http")),
    "token_endpoint": Field(_url("https", "http")), "userinfo_endpoint": Field(_url("https", "http")),
    "client_id": Field(_text(512)), "client_secret": Field(_text(2048), True),
    "redirect_uri": Field(_url("https", "http")), "scopes": Field(_text(512)),
}
# Keys a user may set in their own SMTP override.
USER_SMTP_KEYS = ("host", "port", "username", "password", "security", "from_address", "from_name")

CATEGORY_SCHEMAS: dict[str, dict[str, Field]] = {
    "smtp": _SMTP, "imap": _IMAP, "auth_ad": _DIRECTORY, "auth_ldap": _DIRECTORY,
}


def is_admin_category(category: str) -> bool:
    return category in ADMIN_CATEGORIES


def is_user_category(category: str) -> bool:
    return category.startswith(USER_SMTP_PREFIX)


def schema_field(category: str, key: str) -> Field | None:
    """The typed field for a key of a schema-bound category (raises for unknown keys), else None."""
    if category == "auth_sso":
        provider, dot, name = key.partition(".")
        if not dot or not _PROVIDER_RE.match(provider) or name not in _SSO_PROVIDER:
            raise SettingRuleViolation(
                "auth_sso keys look like <provider>.<field>, e.g. azure.client_id; fields: " + ", ".join(_SSO_PROVIDER))
        return _SSO_PROVIDER[name]
    if is_user_category(category):
        if key not in USER_SMTP_KEYS:
            raise SettingRuleViolation(f"'{key}' is not a personal SMTP setting")
        return _SMTP[key]
    schema = CATEGORY_SCHEMAS.get(category)
    if schema is None:
        return None
    if key not in schema:
        raise SettingRuleViolation(f"'{key}' is not a {category} setting; use one of: " + ", ".join(schema))
    return schema[key]


def is_secret_key(category: str, key: str) -> bool:
    field = schema_field(category, key)
    return bool(field and field.secret)


def validate_setting(category: str, key: str, value: str, is_secret: bool) -> None:
    if not NAME_RE.match(category):
        raise SettingRuleViolation("category must match [a-z0-9_.-] (max 100)")
    if not NAME_RE.match(key):
        raise SettingRuleViolation("config_key must match [a-z0-9_.-] (max 100)")
    field = schema_field(category, key)
    if field is not None:
        if field.secret and not is_secret:
            raise SettingRuleViolation(f"'{key}' is a secret: set is_secret=true")
        try:
            field.check(value.strip())
        except SettingRuleViolation as exc:
            raise SettingRuleViolation(f"{category}.{key} {exc}") from None
        return
    is_locator = key.endswith(("_url", "_uri", "endpoint"))
    if not is_locator and any(h in key for h in SECRET_HINTS) and not is_secret:
        raise SettingRuleViolation(f"'{key}' looks like a secret: set is_secret=true")
    if category == "storage_paths":
        if not value.startswith("/") or ".." in value.split("/"):
            raise SettingRuleViolation("storage paths must be absolute and must not contain '..'")
    if is_locator and not is_secret:
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https", "ldap", "ldaps") or not parsed.netloc:
            raise SettingRuleViolation(f"'{key}' must be an absolute http(s)/ldap(s) URL")
