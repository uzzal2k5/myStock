"""Sign-in methods and group-based access decisions (pure domain logic, no I/O)."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field

from app.models.role import TenantRole

# Settings category of each external sign-in method; only one may be enabled per tenant.
METHOD_CATEGORY = {"ad": "auth_ad", "ldap": "auth_ldap", "sso": "auth_sso"}
METHOD_LABEL = {"ad": "Microsoft Active Directory", "ldap": "LDAP", "sso": "Single sign-on"}


@dataclass(frozen=True)
class DirectoryIdentity:
    """A user the directory accepted, with the common names (lower-cased) of their groups."""

    dn: str
    groups: frozenset[str] = frozenset()


@dataclass(frozen=True)
class GroupPolicy:
    allowed_group: str | None = None
    admin_group: str | None = None
    role_map: tuple[tuple[str, uuid.UUID], ...] = ()
    contributor_group: str | None = None

    @property
    def group_based(self) -> bool:
        return bool(self.allowed_group or self.admin_group or self.contributor_group or self.role_map)

    @classmethod
    def from_settings(cls, values: dict[str, str]) -> "GroupPolicy":
        def cn(key: str) -> str | None:
            v = (values.get(key) or "").strip()
            return v.lower() or None

        role_map: list[tuple[str, uuid.UUID]] = []
        try:
            for row in json.loads(values.get("group_role_map") or "[]"):
                role_map.append((str(row["group"]).strip().lower(), uuid.UUID(str(row["role_id"]))))
        except (ValueError, KeyError, TypeError):
            role_map = []
        return cls(cn("allowed_group_cn"), cn("admin_group_cn"), tuple(role_map), cn("contributor_group_cn"))


@dataclass(frozen=True)
class GroupDecision:
    allowed: bool
    tenant_role: TenantRole = TenantRole.USER
    role_id: uuid.UUID | None = None
    matched: tuple[str, ...] = field(default_factory=tuple)


def decide_access(policy: GroupPolicy, groups: frozenset[str]) -> GroupDecision:
    """Members of the admin group become Tenant Administrators. Everyone else needs the allowed
    group (or, with no allowed group set, any mapped group) and gets the first mapped role.
    Members of the contributor group become Contributors (they need no allowed group either)."""
    if policy.admin_group and policy.admin_group in groups:
        return GroupDecision(True, TenantRole.ADMIN, None, (policy.admin_group,))
    mapped = next(((g, r) for g, r in policy.role_map if g in groups), None)
    contributor = bool(policy.contributor_group and policy.contributor_group in groups)
    if contributor:
        allowed = True
    elif policy.allowed_group:
        allowed = policy.allowed_group in groups
    else:
        allowed = mapped is not None
    if not allowed:
        return GroupDecision(False)
    role_id = mapped[1] if mapped else None  # None: the built-in Tenant User role
    matched = tuple(g for g in (policy.allowed_group, policy.contributor_group if contributor else None,
                                mapped[0] if mapped else None) if g and g in groups)
    return GroupDecision(True, TenantRole.CONTRIBUTOR if contributor else TenantRole.USER, role_id, matched)


@dataclass
class TestStep:
    ok: bool
    message: str


@dataclass
class ConnectionTest:
    """Result of a sign-in configuration test, shown to the Tenant Administrator."""

    steps: list[TestStep] = field(default_factory=list)

    def add(self, ok: bool, message: str) -> bool:
        self.steps.append(TestStep(ok, message))
        return ok

    @property
    def ok(self) -> bool:
        return bool(self.steps) and all(s.ok for s in self.steps)

    @property
    def summary(self) -> str:
        failed = [s.message for s in self.steps if not s.ok]
        return failed[0] if failed else "All checks passed"
