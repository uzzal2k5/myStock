"""Tenant domain personalisation: validation and the DNS TXT challenge that proves ownership."""

from __future__ import annotations

import ipaddress
import re
import secrets
from enum import Enum

LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
TLD_RE = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")
# Names that never reach a tenant's portal from the internet.
RESERVED_SUFFIXES = ("localhost", "local", "internal", "invalid", "test", "example", "lan", "home.arpa")  # hardcoding: allow (special-use DNS names, RFC 6761)
CHALLENGE_LABEL = "_mystock-challenge"
CHALLENGE_PREFIX = "mystock-verify="


class DomainStatus(str, Enum):
    NONE = "none"
    PENDING = "pending"  # saved, waiting for the TXT record
    VERIFIED = "verified"


def normalize_domain(raw: str) -> str:
    """Lower-case, IDNA-encoded host name such as "inventory.acme.com", or ValueError."""
    text = (raw or "").strip().lower().rstrip(".")
    if not text:
        raise ValueError("Enter a domain name, for example inventory.example.org")
    if "://" in text or "/" in text or ":" in text or "@" in text or " " in text:
        raise ValueError("Enter only the domain name, without https://, a path or a port")
    try:
        ipaddress.ip_address(text)
    except ValueError:
        pass
    else:
        raise ValueError("Use a domain name, not an IP address")
    if text.startswith("*."):
        raise ValueError("Wildcard domains are not supported")
    try:
        text = text.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError("The domain name contains characters that are not allowed") from exc
    if len(text) > 253:
        raise ValueError("The domain name must be at most 253 characters")
    labels = text.split(".")
    if len(labels) < 2:
        raise ValueError("Use a fully qualified domain name, for example inventory.example.org")
    if not all(LABEL_RE.match(label) for label in labels):
        raise ValueError("Each part of the domain may use letters, digits and hyphens (1-63 characters), "
                         "and may not start or end with a hyphen")
    if not TLD_RE.match(labels[-1]):
        raise ValueError("The domain must end in a valid top-level domain such as .com or .org")
    if any(text == s or text.endswith("." + s) for s in RESERVED_SUFFIXES):
        raise ValueError("This domain is reserved and cannot be reached from the internet")
    return text


def new_token() -> str:
    return secrets.token_hex(16)


def challenge_name(domain: str) -> str:
    return f"{CHALLENGE_LABEL}.{domain}"


def challenge_value(token: str) -> str:
    return f"{CHALLENGE_PREFIX}{token}"
