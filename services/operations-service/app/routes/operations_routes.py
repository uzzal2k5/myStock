from fastapi import APIRouter, Depends
from tenant_auth import require_permission, require_tenant_admin

from app.routes import operations_controllers as c
from app.schemas.operations_dtos import (
    DashboardSummaryResponse,
    MeetingPage,
    MeetingResponse,
    SyncTasksResponse,
    TaskAuditPage,
    TaskHistoryList,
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
# Status changes and comments, newest first (written by create/update; never edited).
router.add_api_route("/tasks/{task_id}/history", c.task_history, methods=["GET"], response_model=TaskHistoryList,
                     dependencies=perm("tasks", "read"))
# Every task event in the tenant, for Settings → Audit log (Tenant Administrators only).
router.add_api_route("/audit", c.task_audit, methods=["GET"], response_model=TaskAuditPage,
                     dependencies=[Depends(require_tenant_admin())])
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
