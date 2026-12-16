"""Publishes ``task.assigned``; the Communication Service delivers the SMTP notification."""

from __future__ import annotations

from event_bus import EventPublisher, Topics

from ...domain.entities.task import Task


class EventBusTaskNotifier:
    def __init__(self, publisher: EventPublisher):
        self.publisher = publisher

    async def task_assigned(self, task: Task) -> None:
        await self.publisher.publish(Topics.TASK_ASSIGNED, str(task.tenant_id), {
            "task_id": str(task.task_id), "assigned_to": str(task.assigned_to), "title": task.title,
            "priority": task.priority, "description": task.description,
            "due_date": task.due_date.isoformat() if task.due_date else None})
