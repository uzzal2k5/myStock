from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from typing import Any

from app.models.meeting import Meeting
from app.models.task import Task


class TaskRepository(ABC):
    @abstractmethod
    async def add(self, task: Task) -> None: ...

    @abstractmethod
    async def get(self, task_id: uuid.UUID, *, for_update: bool = False) -> Task | None: ...

    @abstractmethod
    async def update(self, task: Task) -> None: ...

    @abstractmethod
    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[Task], int]: ...

    @abstractmethod
    async def count_pending(self) -> int: ...


class MeetingRepository(ABC):
    @abstractmethod
    async def add(self, meeting: Meeting) -> None: ...

    @abstractmethod
    async def get(self, meeting_id: uuid.UUID, *, for_update: bool = False) -> Meeting | None: ...

    @abstractmethod
    async def update(self, meeting: Meeting) -> None: ...

    @abstractmethod
    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[Meeting], int]: ...


class OperationsUnitOfWork(ABC):
    tasks: TaskRepository
    meetings: MeetingRepository

    async def __aenter__(self) -> "OperationsUnitOfWork":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None
