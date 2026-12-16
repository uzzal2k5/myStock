from __future__ import annotations

import uuid
from typing import Protocol

from ...domain.entities.meeting import Meeting
from ...domain.entities.task import Task


class TaskNotifier(Protocol):
    async def task_assigned(self, task: Task) -> None: ...


class OperationsCounters(Protocol):
    async def set_pending_tasks(self, tenant_id: uuid.UUID, value: int) -> None: ...

    async def schedule_meeting(self, meeting: Meeting) -> None: ...

    async def summary(self, tenant_id: uuid.UUID, window_days: int) -> dict[str, int]: ...
