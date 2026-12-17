from __future__ import annotations

import math
import uuid
from datetime import datetime

from fastapi import Depends, Query
from tenant_auth import AuthContext, get_auth_context
from tenant_db import PageParams

from app.services.dashboard_summary import DashboardSummary
from app.services.meeting_tracker import MeetingTracker
from app.services.task_tracker import TaskTracker
from app.models.task_enums import TaskPriority, TaskStatus
from app.schemas.operations_dtos import (
    DashboardSummaryResponse,
    MeetingCreate,
    MeetingPage,
    MeetingResponse,
    MeetingUpdate,
    SyncTasksResponse,
    TaskAuditEntry,
    TaskAuditPage,
    TaskCreate,
    TaskHistoryList,
    TaskHistoryResponse,
    TaskPage,
    TaskResponse,
    TaskUpdate,
)
from app.core.dependencies import dashboard, meeting_tracker, task_tracker


def _pages(total: int, limit: int) -> int:
    return math.ceil(total / limit) if total else 0


def _enum_values(data: dict) -> dict:
    return {k: (v.value if hasattr(v, "value") else v) for k, v in data.items()}


async def dashboard_summary(ctx: AuthContext = Depends(get_auth_context),
                            uc: DashboardSummary = Depends(dashboard)) -> DashboardSummaryResponse:
    return DashboardSummaryResponse(**await uc.execute(ctx.tenant_id))


async def list_tasks(q: str | None = Query(None, max_length=100), status: TaskStatus | None = None,
                     priority: TaskPriority | None = None, assigned_to: uuid.UUID | None = None,
                     due_before: datetime | None = None, p: PageParams = Depends(),
                     ctx: AuthContext = Depends(get_auth_context), uc: TaskTracker = Depends(task_tracker)) -> TaskPage:
    items, total = await uc.list(ctx.tenant_id, p.offset, p.limit, {
        "q": q, "status": status.value if status else None, "priority": priority.value if priority else None,
        "assigned_to": assigned_to, "due_before": due_before})
    return TaskPage(items=[TaskResponse.model_validate(t) for t in items], total=total, page=p.page,
                    limit=p.limit, pages=_pages(total, p.limit))


async def create_task(body: TaskCreate, ctx: AuthContext = Depends(get_auth_context),
                      uc: TaskTracker = Depends(task_tracker)) -> TaskResponse:
    task, dispatched = await uc.create(ctx.tenant_id, _enum_values(body.model_dump()), ctx.user_id, ctx.email)
    return TaskResponse.model_validate(task).model_copy(update={"notification_dispatched": dispatched})


async def get_task(task_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                   uc: TaskTracker = Depends(task_tracker)) -> TaskResponse:
    return TaskResponse.model_validate(await uc.get(ctx.tenant_id, task_id))


async def update_task(task_id: uuid.UUID, body: TaskUpdate, ctx: AuthContext = Depends(get_auth_context),
                      uc: TaskTracker = Depends(task_tracker)) -> TaskResponse:
    changes = _enum_values(body.model_dump(exclude_unset=True))
    comment = changes.pop("comment", None)
    task, dispatched = await uc.update(ctx.tenant_id, task_id, changes, ctx.user_id, ctx.email, comment)
    return TaskResponse.model_validate(task).model_copy(update={"notification_dispatched": dispatched})


async def task_history(task_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                       uc: TaskTracker = Depends(task_tracker)) -> TaskHistoryList:
    return TaskHistoryList(items=[TaskHistoryResponse.model_validate(e) for e in await uc.history(ctx.tenant_id, task_id)])


async def task_audit(p: PageParams = Depends(), ctx: AuthContext = Depends(get_auth_context),
                     uc: TaskTracker = Depends(task_tracker)) -> TaskAuditPage:
    entries, total = await uc.audit(ctx.tenant_id, p.offset, p.limit)
    items = [TaskAuditEntry(
        audit_id=e.history_id, action=f"task.{e.action}", target_id=str(e.task_id), actor_id=e.actor_id,
        actor_email=e.actor_email, source_ip=e.source_ip, user_agent=e.user_agent, correlation_id=e.correlation_id,
        details={"task_id": str(e.task_id), "from_status": e.from_status, "to_status": e.to_status,
                 "comment": e.comment, "changes": e.changes}, created_at=e.created_at) for e in entries]
    return TaskAuditPage(items=items, total=total, page=p.page, limit=p.limit, pages=_pages(total, p.limit))


async def list_meetings(q: str | None = Query(None, max_length=100), since: datetime | None = None,
                        until: datetime | None = None, p: PageParams = Depends(),
                        ctx: AuthContext = Depends(get_auth_context),
                        uc: MeetingTracker = Depends(meeting_tracker)) -> MeetingPage:
    items, total = await uc.list(ctx.tenant_id, p.offset, p.limit, {"q": q, "since": since, "until": until})
    return MeetingPage(items=[MeetingResponse.model_validate(m) for m in items], total=total, page=p.page,
                       limit=p.limit, pages=_pages(total, p.limit))


def _meeting_data(body, partial: bool) -> dict:
    data = body.model_dump(exclude_unset=partial, mode="json")
    for key in ("scheduled_at",):
        if getattr(body, key, None) is not None:
            data[key] = getattr(body, key)
    return data


async def create_meeting(body: MeetingCreate, ctx: AuthContext = Depends(get_auth_context),
                         uc: MeetingTracker = Depends(meeting_tracker)) -> MeetingResponse:
    return MeetingResponse.model_validate(await uc.create(ctx.tenant_id, _meeting_data(body, False), ctx.user_id))


async def get_meeting(meeting_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                      uc: MeetingTracker = Depends(meeting_tracker)) -> MeetingResponse:
    return MeetingResponse.model_validate(await uc.get(ctx.tenant_id, meeting_id))


async def update_meeting(meeting_id: uuid.UUID, body: MeetingUpdate, ctx: AuthContext = Depends(get_auth_context),
                         uc: MeetingTracker = Depends(meeting_tracker)) -> MeetingResponse:
    return MeetingResponse.model_validate(await uc.update(ctx.tenant_id, meeting_id, _meeting_data(body, True)))


async def sync_tasks(meeting_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                     uc: MeetingTracker = Depends(meeting_tracker)) -> SyncTasksResponse:
    tasks = await uc.sync_tasks(ctx.tenant_id, meeting_id, ctx.user_id)
    return SyncTasksResponse(meeting_id=meeting_id, created_tasks=len(tasks), task_ids=[t.task_id for t in tasks],
                             notifications_dispatched=sum(1 for t in tasks if t.assigned_to))
