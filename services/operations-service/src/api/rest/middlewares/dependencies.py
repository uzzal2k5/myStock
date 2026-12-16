from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from tenant_db import Database

from ....application.services.ports import OperationsCounters, TaskNotifier
from ....application.use_cases.dashboard_summary import DashboardSummary
from ....application.use_cases.meeting_tracker import MeetingTracker
from ....application.use_cases.task_tracker import TaskTracker
from ....infrastructure.database.db_connection import uow_factory


@dataclass
class Container:
    db: Database
    notifier: TaskNotifier
    counters: OperationsCounters
    window_days: int


def _c(request: Request) -> Container:
    return request.app.state.container


def task_tracker(request: Request) -> TaskTracker:
    c = _c(request)
    return TaskTracker(uow_factory(c.db), c.notifier, c.counters)


def meeting_tracker(request: Request) -> MeetingTracker:
    c = _c(request)
    return MeetingTracker(uow_factory(c.db), c.notifier, c.counters)


def dashboard(request: Request) -> DashboardSummary:
    c = _c(request)
    return DashboardSummary(c.counters, c.window_days)
