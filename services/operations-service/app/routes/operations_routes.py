from fastapi import APIRouter, Depends
from tenant_auth import require_permission

from app.routes import operations_controllers as c
from app.schemas.operations_dtos import (
    DashboardSummaryResponse,
    MeetingPage,
    MeetingResponse,
    SyncTasksResponse,
    TaskPage,
    TaskResponse,
)

router = APIRouter(prefix="/api/v1/operations", tags=["operations"])


def perm(module: str, action: str) -> list:
    return [Depends(require_permission(module, action))]


router.add_api_route("/dashboard/summary", c.dashboard_summary, methods=["GET"],
                     response_model=DashboardSummaryResponse, dependencies=perm("dashboard", "read"))
router.add_api_route("/tasks", c.list_tasks, methods=["GET"], response_model=TaskPage, dependencies=perm("tasks", "read"))
router.add_api_route("/tasks", c.create_task, methods=["POST"], status_code=201, response_model=TaskResponse,
                     dependencies=perm("tasks", "write"))
router.add_api_route("/tasks/{task_id}", c.get_task, methods=["GET"], response_model=TaskResponse,
                     dependencies=perm("tasks", "read"))
router.add_api_route("/tasks/{task_id}", c.update_task, methods=["PATCH"], response_model=TaskResponse,
                     dependencies=perm("tasks", "write"))
router.add_api_route("/meetings", c.list_meetings, methods=["GET"], response_model=MeetingPage,
                     dependencies=perm("meetings", "read"))
router.add_api_route("/meetings", c.create_meeting, methods=["POST"], status_code=201, response_model=MeetingResponse,
                     dependencies=perm("meetings", "write"))
router.add_api_route("/meetings/{meeting_id}", c.get_meeting, methods=["GET"], response_model=MeetingResponse,
                     dependencies=perm("meetings", "read"))
router.add_api_route("/meetings/{meeting_id}", c.update_meeting, methods=["PATCH"], response_model=MeetingResponse,
                     dependencies=perm("meetings", "write"))
router.add_api_route("/meetings/{meeting_id}/sync-tasks", c.sync_tasks, methods=["POST"], status_code=201,
                     response_model=SyncTasksResponse, dependencies=perm("tasks", "write"))

PUBLIC_PATHS: set[str] = set()
