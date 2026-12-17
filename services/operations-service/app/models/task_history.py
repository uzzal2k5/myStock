from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

# Fields whose old and new values are kept in a history entry.
TRACKED_FIELDS = ("title", "description", "assigned_to", "priority", "status", "due_date")


def _jsonable(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def field_changes(before: dict[str, Any], after: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """{field: {"from": old, "to": new}} for every tracked field that changed."""
    return {k: {"from": _jsonable(before.get(k)), "to": _jsonable(after.get(k))}
            for k in TRACKED_FIELDS if before.get(k) != after.get(k)}


@dataclass
class TaskHistoryEntry:
    """One event in a task's life: created, status_changed, updated or commented. Never changed."""

    tenant_id: uuid.UUID
    task_id: uuid.UUID
    action: str
    from_status: str | None = None
    to_status: str | None = None
    comment: str | None = None
    changes: dict[str, Any] = field(default_factory=dict)
    actor_id: uuid.UUID | None = None
    actor_email: str | None = None
    source_ip: str | None = None
    user_agent: str | None = None
    correlation_id: str | None = None
    history_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @classmethod
    def for_update(cls, tenant_id: uuid.UUID, task_id: uuid.UUID, changes: dict[str, dict[str, Any]],
                   comment: str | None, **actor: Any) -> "TaskHistoryEntry | None":
        """The entry for an update, or None when nothing changed and there is no comment."""
        if not changes and not comment:
            return None
        status = changes.get("status")
        action = "status_changed" if status else ("updated" if changes else "commented")
        return cls(tenant_id=tenant_id, task_id=task_id, action=action,
                   from_status=status["from"] if status else None, to_status=status["to"] if status else None,
                   comment=comment, changes=changes, **actor)
