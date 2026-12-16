from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from ..value_objects.task_enums import PENDING_STATUSES, TaskPriority, TaskStatus


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Task:
    tenant_id: uuid.UUID
    title: str
    created_by: uuid.UUID
    description: str | None = None
    assigned_to: uuid.UUID | None = None
    priority: str = TaskPriority.MEDIUM.value
    status: str = TaskStatus.OPEN.value
    due_date: datetime | None = None
    source_meeting_id: uuid.UUID | None = None
    completed_at: datetime | None = None
    task_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    def __post_init__(self) -> None:
        TaskPriority(self.priority)
        TaskStatus(self.status)

    @property
    def is_pending(self) -> bool:
        return TaskStatus(self.status) in PENDING_STATUSES

    def update(self, changes: dict[str, Any]) -> bool:
        """Apply changes; returns True when the assignee changed (a notification is due)."""
        reassigned = "assigned_to" in changes and changes["assigned_to"] != self.assigned_to
        for key, value in changes.items():
            setattr(self, key, value)
        TaskPriority(self.priority)
        status = TaskStatus(self.status)
        if status is TaskStatus.DONE and self.completed_at is None:
            self.completed_at = _now()
        elif status is not TaskStatus.DONE:
            self.completed_at = None
        self.updated_at = _now()
        return reassigned and self.assigned_to is not None
