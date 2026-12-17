from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

# The human-readable Tenant ID people type at sign-in, e.g. "acme-corp".
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
# Kept for paths that would collide with routes or are confusing as an identifier.
RESERVED_SLUGS = frozenset({"admin", "api", "internal", "system", "root", "platform", "login", "logout"})


def slugify(text: str) -> str:
    """Plain-text Tenant ID from a display name: "Acme Corp (EU)" -> "acme-corp-eu"."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug[:63].strip("-")


def validate_slug(slug: str) -> str:
    slug = (slug or "").strip().lower()
    if not SLUG_RE.match(slug):
        raise ValueError("Tenant ID must be 1-63 lowercase letters, digits or hyphens, "
                         "starting and ending with a letter or digit")
    if slug in RESERVED_SLUGS:
        raise ValueError(f"Tenant ID '{slug}' is reserved")
    return slug


@dataclass
class Tenant:
    name: str
    slug: str
    tenant_id: uuid.UUID = field(default_factory=uuid.uuid4)
    status: str = "active"
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    # Personalised portal domain (models/tenant_domain.py); status none | pending | verified.
    custom_domain: str | None = None
    domain_status: str = "none"
    domain_token: str | None = None
    domain_updated_at: datetime | None = None
    domain_verified_at: datetime | None = None

    def __post_init__(self) -> None:
        self.slug = validate_slug(self.slug)

    @property
    def is_active(self) -> bool:
        return self.status == "active"
