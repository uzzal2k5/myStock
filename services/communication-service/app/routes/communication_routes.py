from fastapi import APIRouter, Depends
from tenant_auth import require_permission

from app.routes import email_controllers as c
from app.schemas.email_dtos import AlertRunResponse, EmailPage, EmailResponse, EmailSendResponse, SyncInboxResponse

router = APIRouter(prefix="/api/v1/communications", tags=["communications"])


def perm(action: str, module: str = "email") -> list:
    return [Depends(require_permission(module, action))]


router.add_api_route("/emails", c.list_emails, methods=["GET"], response_model=EmailPage, dependencies=perm("read"))
router.add_api_route("/emails/send", c.send_email, methods=["POST"], status_code=202,
                     response_model=EmailSendResponse, dependencies=perm("write"))
router.add_api_route("/emails/sync-inbox", c.sync_inbox, methods=["POST"], response_model=SyncInboxResponse,
                     dependencies=perm("write"))
router.add_api_route("/emails/{email_id}", c.get_email, methods=["GET"], response_model=EmailResponse,
                     dependencies=perm("read"))
router.add_api_route("/emails/{email_id}/link", c.link_email, methods=["PATCH"], response_model=EmailResponse,
                     dependencies=perm("write"))
router.add_api_route("/emails/{email_id}/attachments/{file_id}", c.download_attachment, methods=["GET"],
                     dependencies=perm("read"))
router.add_api_route("/alerts/run", c.run_alerts_for_tenant, methods=["POST"], response_model=AlertRunResponse,
                     dependencies=perm("write", "settings"))

PUBLIC_PATHS: set[str] = set()
