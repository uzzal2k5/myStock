from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.models.task import Task


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class ActionItem:
    title: str
    assigned_to: uuid.UUID | None = None
    due_date: datetime | None = None
    priority: str = "medium"
    description: str | None = None
    item_id: uuid.UUID = field(default_factory=uuid.uuid4)
    task_id: uuid.UUID | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"item_id": str(self.item_id), "title": self.title, "description": self.description,
                "assigned_to": str(self.assigned_to) if self.assigned_to else None,
                "due_date": self.due_date.isoformat() if self.due_date else None, "priority": self.priority,
                "task_id": str(self.task_id) if self.task_id else None}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ActionItem":
        def _uuid(v):
            return uuid.UUID(str(v)) if v else None

        due = d.get("due_date")
        if isinstance(due, str):
            due = datetime.fromisoformat(due)
        return cls(title=d["title"], description=d.get("description"), assigned_to=_uuid(d.get("assigned_to")),
                   due_date=due, priority=d.get("priority") or "medium",
                   item_id=_uuid(d.get("item_id")) or uuid.uuid4(), task_id=_uuid(d.get("task_id")))


@dataclass
class Meeting:
    tenant_id: uuid.UUID
    title: str
    scheduled_at: datetime
    created_by: uuid.UUID
    duration_minutes: int = 30
    location: str | None = None
    attendees: list[str] = field(default_factory=list)
    agenda: str | None = None
    notes: str | None = None
    action_items: list[ActionItem] = field(default_factory=list)
    platform: str | None = None  # in_person | teams | google_meet | zoom | slack | other
    join_url: str | None = None
    meeting_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    def unsynced_items(self) -> list[ActionItem]:
        return [i for i in self.action_items if i.task_id is None]

    def to_tasks(self, actor: uuid.UUID) -> list[tuple[ActionItem, Task]]:
        """Convert every not-yet-synced action item into a tracked task (idempotent)."""
        pairs = []
        for item in self.unsynced_items():
            task = Task(tenant_id=self.tenant_id, title=item.title, created_by=actor,
                        description=item.description or f"Action item from meeting: {self.title}",
                        assigned_to=item.assigned_to, priority=item.priority, due_date=item.due_date,
                        source_meeting_id=self.meeting_id)
            item.task_id = task.task_id
            pairs.append((item, task))
        self.updated_at = _now()
        return pairs
