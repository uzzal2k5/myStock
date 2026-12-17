"""DTOs for /api/v1/operations (API ICD section 6)."""

from __future__ import annotations

import uuid
from datetime import datetime

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.task_enums import TaskPriority, TaskStatus


MeetingPlatform = Literal["in_person", "teams", "google_meet", "zoom", "slack", "other"]
# Online meeting link: https only, so a stored link cannot run script when someone clicks it.
JoinUrl = Annotated[str, Field(max_length=2048, pattern=r"^https://[^\s]+$")]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DashboardSummaryResponse(BaseModel):
    vms: int
    hardware: int
    laptops: int
    licenses: int
    subscriptions: int
    domains: int
    ssl_certificates: int
    credentials: int
    open_prs: int
    open_pos: int
    pending_tasks: int
    upcoming_meetings: int
    expiring_within_30_days: int


class TaskCreate(In):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10_000)
    assigned_to: uuid.UUID | None = None
    priority: TaskPriority = TaskPriority.MEDIUM
    status: TaskStatus = TaskStatus.OPEN
    due_date: datetime | None = None


class TaskUpdate(In):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10_000)
    assigned_to: uuid.UUID | None = None
    priority: TaskPriority | None = None
    status: TaskStatus | None = None
    due_date: datetime | None = None
    # Not stored on the task: kept with this update in the task's history.
    comment: str | None = Field(default=None, max_length=4000)


class TaskHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    history_id: uuid.UUID
    task_id: uuid.UUID
    action: str
    from_status: str | None
    to_status: str | None
    comment: str | None
    changes: dict
    actor_id: uuid.UUID | None
    actor_email: str | None
    created_at: datetime


class TaskHistoryList(BaseModel):
    items: list[TaskHistoryResponse]


class TaskAuditEntry(BaseModel):
    """A task history entry in the shape the audit log screen reads (as the other services' audit APIs)."""
    audit_id: uuid.UUID
    action: str
    target_type: str = "task"
    target_id: str
    actor_id: uuid.UUID | None
    actor_email: str | None
    details: dict
    source_ip: str | None
    user_agent: str | None
    correlation_id: str | None
    created_at: datetime


class TaskAuditPage(BaseModel):
    items: list[TaskAuditEntry]
    total: int
    page: int
    limit: int
    pages: int


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    task_id: uuid.UUID
    tenant_id: uuid.UUID
    title: str
    description: str | None
    assigned_to: uuid.UUID | None
    priority: str
    status: str
    due_date: datetime | None
    source_meeting_id: uuid.UUID | None
    completed_at: datetime | None
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime
    notification_dispatched: bool = False


class TaskPage(BaseModel):
    items: list[TaskResponse]
    total: int
    page: int
    limit: int
    pages: int


class ActionItemIn(In):
    item_id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    assigned_to: uuid.UUID | None = None
    due_date: datetime | None = None
    priority: TaskPriority = TaskPriority.MEDIUM


class ActionItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    item_id: uuid.UUID
    title: str
    description: str | None
    assigned_to: uuid.UUID | None
    due_date: datetime | None
    priority: str
    task_id: uuid.UUID | None


class MeetingCreate(In):
    title: str = Field(min_length=1, max_length=255)
    scheduled_at: datetime
    duration_minutes: int = Field(default=30, gt=0, le=24 * 60)
    location: str | None = Field(default=None, max_length=500)
    attendees: list[str] = Field(default_factory=list, max_length=500)
    agenda: str | None = Field(default=None, max_length=20_000)
    notes: str | None = Field(default=None, max_length=100_000)
    action_items: list[ActionItemIn] = Field(default_factory=list, max_length=200)
    platform: MeetingPlatform | None = None
    join_url: JoinUrl | None = None


class MeetingUpdate(In):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    scheduled_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, gt=0, le=24 * 60)
    location: str | None = Field(default=None, max_length=500)
    attendees: list[str] | None = Field(default=None, max_length=500)
    agenda: str | None = Field(default=None, max_length=20_000)
    notes: str | None = Field(default=None, max_length=100_000)
    action_items: list[ActionItemIn] | None = Field(default=None, max_length=200)
    platform: MeetingPlatform | None = None
    join_url: JoinUrl | None = None


class MeetingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    meeting_id: uuid.UUID
    tenant_id: uuid.UUID
    title: str
    scheduled_at: datetime
    duration_minutes: int
    location: str | None
    attendees: list[str]
    agenda: str | None
    notes: str | None
    action_items: list[ActionItemOut]
    platform: str | None = None
    join_url: str | None = None
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime


class MeetingPage(BaseModel):
    items: list[MeetingResponse]
    total: int
    page: int
    limit: int
    pages: int


class SyncTasksResponse(BaseModel):
    meeting_id: uuid.UUID
    created_tasks: int
    task_ids: list[uuid.UUID]
    notifications_dispatched: int
