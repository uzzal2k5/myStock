from __future__ import annotations

import uuid
from typing import Any, Callable

from common_errors import BadRequestError, NotFoundError

from ...domain.entities.task import Task
from ...domain.repositories.interfaces import OperationsUnitOfWork
from ..services.ports import OperationsCounters, TaskNotifier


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

    async def create(self, tenant_id: uuid.UUID, data: dict[str, Any], actor: uuid.UUID) -> tuple[Task, bool]:
        try:
            task = Task(tenant_id=tenant_id, created_by=actor, **data)
        except ValueError as exc:
            raise BadRequestError(str(exc)) from exc
        async with self.uow_factory(tenant_id) as uow:
            await uow.tasks.add(task)
        await self._refresh_counter(tenant_id)
        dispatched = False
        if task.assigned_to:
            await self.notifier.task_assigned(task)
            dispatched = True
        return task, dispatched

    async def update(self, tenant_id: uuid.UUID, task_id: uuid.UUID, changes: dict[str, Any]) -> tuple[Task, bool]:
        async with self.uow_factory(tenant_id) as uow:
            task = await uow.tasks.get(task_id, for_update=True)
            if task is None:
                raise NotFoundError("Task not found")
            try:
                notify = task.update(changes)
            except ValueError as exc:
                raise BadRequestError(str(exc)) from exc
            await uow.tasks.update(task)
        await self._refresh_counter(tenant_id)
        if notify:
            await self.notifier.task_assigned(task)
        return task, notify
