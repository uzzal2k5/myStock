"""Platform RBAC permission catalog.

Roles store permissions as a JSON matrix, e.g. ``{"vm": ["read", "write"], "vault": []}``.
JWTs carry the flattened form ``["vm:read", "vm:write"]``. ``"*"`` grants every action of a module.

``tenant:admin`` is reserved: no role matrix can grant it. The Identity Service adds it to the
token only for users whose tenant role is Tenant Administrator (see ``TENANT_ADMIN_PERMISSION``).

Every user also has a *tenant role* that bounds what their permission role can give them
(see ``effective_permissions``):

* ``tenant_admin``: every permission plus ``tenant:admin``.
* ``contributor``: the Contributor baseline (all data entry, no user/role/tenant administration)
  plus whatever their assigned role adds ("explicitly authorized").
* ``tenant_user``: only what their assigned role grants (read-only by default), and never any
  Vault action other than ``vault:read``: Tenant Users can't add, change or reveal credentials.
"""

from __future__ import annotations

from typing import Iterable, Mapping

PERMISSION_CATALOG: dict[str, tuple[str, ...]] = {
    "users": ("read", "write"),
    "roles": ("read", "write"),
    "vm": ("read", "write", "delete"),
    "hardware": ("read", "write", "delete"),
    "license": ("read", "write", "delete"),
    "domain": ("read", "write", "delete"),
    "inventory": ("read",),
    "vault": ("read", "write", "delete", "reveal", "audit"),
    "procurement": ("read", "write", "review", "approve"),
    "dashboard": ("read",),
    "tasks": ("read", "write"),
    "meetings": ("read", "write"),
    "email": ("read", "write"),
    "settings": ("read", "write"),
    # Reserved: tenant-wide configuration (AD/LDAP/SSO, global SMTP, user tenant roles, audit log).
    "tenant": ("admin",),
}

# Modules that only the tenant role can grant; custom and built-in role matrices may not contain them.
RESERVED_MODULES = frozenset({"tenant"})
TENANT_ADMIN_PERMISSION = "tenant:admin"

WILDCARD = "*"

TENANT_ADMIN = "tenant_admin"
CONTRIBUTOR = "contributor"
TENANT_USER = "tenant_user"
TENANT_ROLES = (TENANT_ADMIN, CONTRIBUTOR, TENANT_USER)

# What the Contributor baseline leaves out: user and role management, tenant configuration,
# the Vault audit trail and procurement approval. A role can still add these explicitly.
_CONTRIBUTOR_EXCLUDED: dict[str, frozenset[str]] = {
    "users": frozenset({"read", "write"}),
    "roles": frozenset({"read", "write"}),
    "settings": frozenset({"write"}),
    "vault": frozenset({"audit"}),
    "procurement": frozenset({"approve"}),
}

# Vault actions a Tenant User never holds, whatever their role grants.
TENANT_USER_DENIED = frozenset({"vault:write", "vault:delete", "vault:reveal", "vault:audit"})


def full_access_matrix() -> dict[str, list[str]]:
    return {module: list(actions) for module, actions in PERMISSION_CATALOG.items()
            if module not in RESERVED_MODULES}


def read_only_matrix() -> dict[str, list[str]]:
    return {module: ["read"] for module, actions in PERMISSION_CATALOG.items()
            if "read" in actions and module not in RESERVED_MODULES}


def contributor_matrix() -> dict[str, list[str]]:
    """Create, edit and delete data in every module, without tenant administration."""
    out: dict[str, list[str]] = {}
    for module, actions in PERMISSION_CATALOG.items():
        if module in RESERVED_MODULES:
            continue
        kept = [a for a in actions if a not in _CONTRIBUTOR_EXCLUDED.get(module, frozenset())]
        if kept:
            out[module] = kept
    return out


def normalise_tenant_role(value: str | None) -> str:
    """Unknown or missing tenant roles get the least privilege."""
    return value if value in TENANT_ROLES else TENANT_USER


def effective_permissions(tenant_role: str | None, role_permissions: Iterable[str]) -> list[str]:
    """Permissions a user's token carries, given their tenant role and their role's permissions."""
    tenant_role = normalise_tenant_role(tenant_role)
    if tenant_role == TENANT_ADMIN:
        return sorted({*flatten(full_access_matrix()), TENANT_ADMIN_PERMISSION})
    granted = {p for p in role_permissions if p.split(":", 1)[0] not in RESERVED_MODULES}
    if tenant_role == CONTRIBUTOR:
        return sorted(granted | set(flatten(contributor_matrix())))
    return sorted(granted - TENANT_USER_DENIED)


def validate_matrix(matrix: Mapping[str, Iterable[str]]) -> dict[str, list[str]]:
    """Return a normalised matrix or raise ValueError on unknown modules/actions."""
    clean: dict[str, list[str]] = {}
    for module, actions in matrix.items():
        if module not in PERMISSION_CATALOG:
            raise ValueError(f"Unknown permission module '{module}'")
        if module in RESERVED_MODULES:
            raise ValueError(f"'{module}' permissions come from the Tenant Administrator role and cannot be "
                             "granted by a role")
        allowed = PERMISSION_CATALOG[module]
        acts = sorted(set(actions))
        for action in acts:
            if action != WILDCARD and action not in allowed:
                raise ValueError(f"Unknown action '{action}' for module '{module}'")
        clean[module] = acts
    return clean


def flatten(matrix: Mapping[str, Iterable[str]]) -> list[str]:
    out: set[str] = set()
    for module, actions in matrix.items():
        for action in actions:
            if action == WILDCARD:
                out.update(f"{module}:{a}" for a in PERMISSION_CATALOG.get(module, ()))
            else:
                out.add(f"{module}:{action}")
    return sorted(out)


def has_permission(granted: Iterable[str], module: str, action: str) -> bool:
    granted = set(granted)
    return f"{module}:{action}" in granted or f"{module}:{WILDCARD}" in granted
