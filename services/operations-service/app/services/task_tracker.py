from __future__ import annotations

import uuid
from typing import Any, Callable

from common_errors import BadRequestError, NotFoundError

from app.models.task import Task
from app.models.task_history import TRACKED_FIELDS, TaskHistoryEntry, field_changes
from app.services.repositories.interfaces import OperationsUnitOfWork
from app.services.ports import OperationsCounters, TaskNotifier


class TaskTracker:
    def __init__(self, uow_factory: Callable[[uuid.UUID], OperationsUnitOfWork], notifier: TaskNotifier,
                 counters: OperationsCounters):
        self.uow_factory = uow_factory
        self.notifier = notifier
        self.counters = counters

    async def _refresh_counter(self, tenant_id: uuid.UUID) -> None:
        async with self.uow_factory(tenant_id) as uow:
            pending = await uow.tasks.count_pending()
        await self.counters.set_pending_tasks(tenant_id, pending)

    async def list(self, tenant_id: uuid.UUID, offset: int, limit: int, filters: dict[str, Any]):
        async with self.uow_factory(tenant_id) as uow:
            return await uow.tasks.list(offset, limit, {k: v for k, v in filters.items() if v is not None})

    async def get(self, tenant_id: uuid.UUID, task_id: uuid.UUID) -> Task:
        async with self.uow_factory(tenant_id) as uow:
            task = await uow.tasks.get(task_id)
        if task is None:
            raise NotFoundError("Task not found")
        return task

    async def create(self, tenant_id: uuid.UUID, data: dict[str, Any], actor: uuid.UUID,
                     actor_email: str | None = None) -> tuple[Task, bool]:
        try:
            task = Task(tenant_id=tenant_id, created_by=actor, **data)
        except ValueError as exc:
            raise BadRequestError(str(exc)) from exc
        async with self.uow_factory(tenant_id) as uow:
            await uow.tasks.add(task)
            await uow.history.add(TaskHistoryEntry(
                tenant_id=tenant_id, task_id=task.task_id, action="created", to_status=task.status,
                changes=field_changes({}, _snapshot(task)), actor_id=actor, actor_email=actor_email))
        await self._refresh_counter(tenant_id)
        dispatched = False
        if task.assigned_to:
            await self.notifier.task_assigned(task)
            dispatched = True
        return task, dispatched

    async def update(self, tenant_id: uuid.UUID, task_id: uuid.UUID, changes: dict[str, Any],
                     actor: uuid.UUID | None = None, actor_email: str | None = None,
                     comment: str | None = None) -> tuple[Task, bool]:
        """Apply changes and record them, with the optional comment, in the task's history."""
        comment = (comment or "").strip() or None
        if not changes and not comment:
            raise BadRequestError("Nothing to update: change a field or add a comment")
        async with self.uow_factory(tenant_id) as uow:
            task = await uow.tasks.get(task_id, for_update=True)
            if task is None:
                raise NotFoundError("Task not found")
            before = _snapshot(task)
            try:
                notify = task.update(changes) if changes else False
            except ValueError as exc:
                raise BadRequestError(str(exc)) from exc
            await uow.tasks.update(task)
            entry = TaskHistoryEntry.for_update(tenant_id, task_id, field_changes(before, _snapshot(task)), comment,
                                                actor_id=actor, actor_email=actor_email)
            if entry is not None:
                await uow.history.add(entry)
        await self._refresh_counter(tenant_id)
        if notify:
            await self.notifier.task_assigned(task)
        return task, notify

    async def history(self, tenant_id: uuid.UUID, task_id: uuid.UUID) -> list[TaskHistoryEntry]:
        async with self.uow_factory(tenant_id) as uow:
            if await uow.tasks.get(task_id) is None:
                raise NotFoundError("Task not found")
            return await uow.history.for_task(task_id)

    async def audit(self, tenant_id: uuid.UUID, offset: int, limit: int) -> tuple[list[TaskHistoryEntry], int]:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.history.list(offset, limit)


def _snapshot(task: Task) -> dict[str, Any]:
    return {k: getattr(task, k) for k in TRACKED_FIELDS}
