"""Immutable RBAC permission matrix value object."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from tenant_auth.permissions import flatten, validate_matrix


@dataclass(frozen=True)
class PermissionMatrix:
    modules: tuple[tuple[str, tuple[str, ...]], ...]

    @classmethod
    def from_mapping(cls, matrix: Mapping[str, list[str]]) -> "PermissionMatrix":
        clean = validate_matrix(matrix)
        return cls(tuple(sorted((m, tuple(a)) for m, a in clean.items())))

    def as_dict(self) -> dict[str, list[str]]:
        return {m: list(a) for m, a in self.modules}

    def flatten(self) -> list[str]:
        return flatten(self.as_dict())
