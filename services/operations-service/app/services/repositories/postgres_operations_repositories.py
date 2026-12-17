from __future__ import annotations

import dataclasses
import uuid
from typing import Any

from platform_logger import request_context
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.meeting import ActionItem, Meeting
from app.models.task import Task
from app.models.task_history import TaskHistoryEntry
from app.services.repositories.interfaces import MeetingRepository, TaskHistoryRepository, TaskRepository
from app.models.task_enums import PENDING_STATUSES
from app.models.db.operations_models import MeetingModel, TaskHistoryModel, TaskModel

_TASK_FIELDS = [f.name for f in dataclasses.fields(Task)]
_HISTORY_FIELDS = [f.name for f in dataclasses.fields(TaskHistoryEntry)]
_MEETING_FIELDS = [f.name for f in dataclasses.fields(Meeting) if f.name != "action_items"]


def _task(row: TaskModel) -> Task:
    return Task(**{f: getattr(row, f) for f in _TASK_FIELDS})


def _meeting(row: MeetingModel) -> Meeting:
    return Meeting(action_items=[ActionItem.from_dict(i) for i in row.action_items],
                   **{f: getattr(row, f) for f in _MEETING_FIELDS})


def _apply_meeting(row: MeetingModel, m: Meeting) -> None:
    for f in _MEETING_FIELDS:
        setattr(row, f, getattr(m, f))
    row.attendees = list(m.attendees)
    row.action_items = [i.as_dict() for i in m.action_items]


class PostgresTaskRepository(TaskRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    def _base(self):
        return select(TaskModel).where(TaskModel.tenant_id == self.t)

    async def add(self, task: Task) -> None:
        self.s.add(TaskModel(**{f: getattr(task, f) for f in _TASK_FIELDS}))
        await self.s.flush()

    async def get(self, task_id: uuid.UUID, *, for_update: bool = False) -> Task | None:
        stmt = self._base().where(TaskModel.task_id == task_id)
        row = await self.s.scalar(stmt.with_for_update() if for_update else stmt)
        return _task(row) if row else None

    async def update(self, task: Task) -> None:
        row = await self.s.scalar(self._base().where(TaskModel.task_id == task.task_id))
        for f in _TASK_FIELDS:
            setattr(row, f, getattr(task, f))
        await self.s.flush()

    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[Task], int]:
        stmt = self._base()
        if q := filters.pop("q", None):
            stmt = stmt.where(or_(TaskModel.title.ilike(f"%{q}%"), TaskModel.description.ilike(f"%{q}%")))
        if due_before := filters.pop("due_before", None):
            stmt = stmt.where(TaskModel.due_date <= due_before)
        for key, value in filters.items():
            stmt = stmt.where(getattr(TaskModel, key) == value)
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self.s.scalars(stmt.order_by(TaskModel.due_date.asc().nulls_last(), TaskModel.created_at.desc())
                                    .offset(offset).limit(limit))
        return [_task(r) for r in rows], int(total or 0)

    async def count_pending(self) -> int:
        return int(await self.s.scalar(select(func.count()).select_from(TaskModel).where(
            TaskModel.tenant_id == self.t, TaskModel.status.in_([s.value for s in PENDING_STATUSES]))) or 0)


class PostgresTaskHistoryRepository(TaskHistoryRepository):
    """Append-only; the request's IP, user agent and correlation ID are filled in when not given."""

    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    async def add(self, entry: TaskHistoryEntry) -> None:
        row = {f: getattr(entry, f) for f in _HISTORY_FIELDS}
        for key, value in request_context().items():
            row[key] = row[key] or value
        self.s.add(TaskHistoryModel(**row))
        await self.s.flush()

    def _entry(self, row: TaskHistoryModel) -> TaskHistoryEntry:
        return TaskHistoryEntry(**{f: getattr(row, f) for f in _HISTORY_FIELDS})

    async def for_task(self, task_id: uuid.UUID) -> list[TaskHistoryEntry]:
        rows = await self.s.scalars(select(TaskHistoryModel).where(
            TaskHistoryModel.tenant_id == self.t, TaskHistoryModel.task_id == task_id)
            .order_by(TaskHistoryModel.created_at.desc()))
        return [self._entry(r) for r in rows]

    async def list(self, offset: int, limit: int) -> tuple[list[TaskHistoryEntry], int]:
        stmt = select(TaskHistoryModel).where(TaskHistoryModel.tenant_id == self.t)
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self.s.scalars(stmt.order_by(TaskHistoryModel.created_at.desc()).offset(offset).limit(limit))
        return [self._entry(r) for r in rows], int(total or 0)


class PostgresMeetingRepository(MeetingRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    def _base(self):
        return select(MeetingModel).where(MeetingModel.tenant_id == self.t)

    async def add(self, meeting: Meeting) -> None:
        row = MeetingModel()
        _apply_meeting(row, meeting)
        self.s.add(row)
        await self.s.flush()

    async def get(self, meeting_id: uuid.UUID, *, for_update: bool = False) -> Meeting | None:
        stmt = self._base().where(MeetingModel.meeting_id == meeting_id)
        row = await self.s.scalar(stmt.with_for_update() if for_update else stmt)
        return _meeting(row) if row else None

    async def update(self, meeting: Meeting) -> None:
        row = await self.s.scalar(self._base().where(MeetingModel.meeting_id == meeting.meeting_id))
        _apply_meeting(row, meeting)
        await self.s.flush()

    async def list(self, offset: int, limit: int, filters: dict[str, Any]) -> tuple[list[Meeting], int]:
        stmt = self._base()
        if q := filters.pop("q", None):
            stmt = stmt.where(MeetingModel.title.ilike(f"%{q}%"))
        if since := filters.pop("since", None):
            stmt = stmt.where(MeetingModel.scheduled_at >= since)
        if until := filters.pop("until", None):
            stmt = stmt.where(MeetingModel.scheduled_at <= until)
        total = await self.s.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self.s.scalars(stmt.order_by(MeetingModel.scheduled_at.desc()).offset(offset).limit(limit))
        return [_meeting(r) for r in rows], int(total or 0)
