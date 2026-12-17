from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class TestStep:
    ok: bool
    message: str


@dataclass
class ConnectionTest:
    """Result of a meeting client connection test, shown to the Tenant Administrator."""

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
