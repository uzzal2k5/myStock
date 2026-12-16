"""Platform RBAC permission catalog.

Roles store permissions as a JSON matrix, e.g. ``{"vm": ["read", "write"], "vault": []}``.
JWTs carry the flattened form ``["vm:read", "vm:write"]``. ``"*"`` grants every action of a module.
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
    "procurement": ("read", "write", "approve"),
    "dashboard": ("read",),
    "tasks": ("read", "write"),
    "meetings": ("read", "write"),
    "email": ("read", "write"),
    "settings": ("read", "write"),
}

WILDCARD = "*"


def full_access_matrix() -> dict[str, list[str]]:
    return {module: list(actions) for module, actions in PERMISSION_CATALOG.items()}


def read_only_matrix() -> dict[str, list[str]]:
    return {module: ["read"] for module, actions in PERMISSION_CATALOG.items() if "read" in actions}


def validate_matrix(matrix: Mapping[str, Iterable[str]]) -> dict[str, list[str]]:
    """Return a normalised matrix or raise ValueError on unknown modules/actions."""
    clean: dict[str, list[str]] = {}
    for module, actions in matrix.items():
        if module not in PERMISSION_CATALOG:
            raise ValueError(f"Unknown permission module '{module}'")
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
