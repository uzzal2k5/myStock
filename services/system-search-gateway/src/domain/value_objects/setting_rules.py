"""Validation rules for dynamic tenant settings."""

from __future__ import annotations

import re
from urllib.parse import urlparse

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.\-]{0,99}$")
SECRET_HINTS = ("password", "secret", "token", "api_key", "private_key", "client_secret")
MASK = "********"

# Well-known categories consumed by services (documentation + validation hints).
KNOWN_CATEGORIES = {
    "storage_paths": "Absolute directories, e.g. email_attachments_dir, procurement_quotes_dir",
    "smtp": "host, port, username, password*, security (starttls|ssl|none), from_address",
    "imap": "host, port, username, password*, security (ssl|starttls|none), mailbox",
    "auth_ad": "server_uri, bind_dn_template, username_source, jit_provision, default_role_id",
    "auth_ldap": "server_uri, bind_dn_template, username_source, jit_provision, default_role_id",
    "auth_sso": "<provider>.authorization_endpoint, .token_endpoint, .userinfo_endpoint, .client_id, "
                ".client_secret*, .redirect_uri, .scopes",
    "alerts": "expiry_warning_days, notification_emails",
    "urls": "External URLs used by the tenant (portal_url, ...)",
}


class SettingRuleViolation(ValueError):
    pass


def validate_setting(category: str, key: str, value: str, is_secret: bool) -> None:
    if not NAME_RE.match(category):
        raise SettingRuleViolation("category must match [a-z0-9_.-] (max 100)")
    if not NAME_RE.match(key):
        raise SettingRuleViolation("config_key must match [a-z0-9_.-] (max 100)")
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
