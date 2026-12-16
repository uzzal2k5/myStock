"""Inbound async listener: ``task.assigned`` (from Operations) -> SMTP notification to the assignee."""

from __future__ import annotations

import logging
import uuid

from event_bus import Event, EventConsumer, Topics

from ...application.use_cases.notifications import TaskAssignmentNotifier

logger = logging.getLogger(__name__)


def register(consumer: EventConsumer, notifier_factory, redis) -> None:
    async def handle(event: Event) -> None:
        # at-least-once delivery: dedupe on event_id so a redelivered event never emails twice
        if not await redis.set(f"tenant:{event.tenant_id}:events:done:{event.event_id}", "1", ex=86400, nx=True):
            return
        notifier: TaskAssignmentNotifier = notifier_factory()
        delivered = await notifier.handle(uuid.UUID(event.tenant_id), event.payload)
        logger.info("task_assignment_processed", extra={"event_id": event.event_id, "delivered": delivered})

    consumer.subscribe(Topics.TASK_ASSIGNED, handle)
