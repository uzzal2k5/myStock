from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class TaskAssigned:
    """Consumed by the Communication Service, which emails the assignee via tenant SMTP."""

    tenant_id: uuid.UUID
    task_id: uuid.UUID
    assigned_to: uuid.UUID
    title: str
    priority: str
    due_date: datetime | None
