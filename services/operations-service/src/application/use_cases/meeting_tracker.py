from __future__ import annotations

import uuid
from typing import Any, Callable

from common_errors import NotFoundError

from ...domain.entities.meeting import ActionItem, Meeting
from ...domain.entities.task import Task
from ...domain.repositories.interfaces import OperationsUnitOfWork
from ..services.ports import OperationsCounters, TaskNotifier


class MeetingTracker:
    def __init__(self, uow_factory: Callable[[uuid.UUID], OperationsUnitOfWork], notifier: TaskNotifier,
                 counters: OperationsCounters):
        self.uow_factory = uow_factory
        self.notifier = notifier
        self.counters = counters

    async def list(self, tenant_id: uuid.UUID, offset: int, limit: int, filters: dict[str, Any]):
        async with self.uow_factory(tenant_id) as uow:
            return await uow.meetings.list(offset, limit, {k: v for k, v in filters.items() if v is not None})

    async def get(self, tenant_id: uuid.UUID, meeting_id: uuid.UUID) -> Meeting:
        async with self.uow_factory(tenant_id) as uow:
            meeting = await uow.meetings.get(meeting_id)
        if meeting is None:
            raise NotFoundError("Meeting not found")
        return meeting

    async def create(self, tenant_id: uuid.UUID, data: dict[str, Any], actor: uuid.UUID) -> Meeting:
        items = [ActionItem.from_dict(i) for i in data.pop("action_items", [])]
        meeting = Meeting(tenant_id=tenant_id, created_by=actor, action_items=items, **data)
        async with self.uow_factory(tenant_id) as uow:
            await uow.meetings.add(meeting)
        await self.counters.schedule_meeting(meeting)
        return meeting

    async def update(self, tenant_id: uuid.UUID, meeting_id: uuid.UUID, changes: dict[str, Any]) -> Meeting:
        async with self.uow_factory(tenant_id) as uow:
            meeting = await uow.meetings.get(meeting_id, for_update=True)
            if meeting is None:
                raise NotFoundError("Meeting not found")
            if "action_items" in changes:
                existing = {i.item_id: i.task_id for i in meeting.action_items}
                items = [ActionItem.from_dict(i) for i in changes.pop("action_items")]
                for item in items:  # keep links to tasks already created for an item
                    item.task_id = item.task_id or existing.get(item.item_id)
                meeting.action_items = items
            for key, value in changes.items():
                setattr(meeting, key, value)
            await uow.meetings.update(meeting)
        await self.counters.schedule_meeting(meeting)
        return meeting

    async def sync_tasks(self, tenant_id: uuid.UUID, meeting_id: uuid.UUID, actor: uuid.UUID) -> list[Task]:
        async with self.uow_factory(tenant_id) as uow:
            meeting = await uow.meetings.get(meeting_id, for_update=True)
            if meeting is None:
                raise NotFoundError("Meeting not found")
            pairs = meeting.to_tasks(actor)
            for _, task in pairs:
                await uow.tasks.add(task)
            await uow.meetings.update(meeting)
            pending = await uow.tasks.count_pending()
        await self.counters.set_pending_tasks(tenant_id, pending)
        tasks = [t for _, t in pairs]
        for task in tasks:
            if task.assigned_to:
                await self.notifier.task_assigned(task)
        return tasks
