from fastapi import APIRouter, Depends
from tenant_auth import require_authenticated, require_permission

from app.routes import email_controllers as c
from app.routes import inquiry_controllers as i
from app.routes import notification_controllers as n
from app.schemas.email_dtos import (
    AlertRunResponse,
    EmailPage,
    EmailResponse,
    EmailSendResponse,
    InquiryResponse,
    NotificationChangeResponse,
    NotificationPage,
    SyncInboxResponse,
    UnreadCountResponse,
)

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

# Notification bell: every signed-in user, always limited to their own notifications.
own = [Depends(require_authenticated)]
router.add_api_route("/notifications", n.list_notifications, methods=["GET"], response_model=NotificationPage,
                     dependencies=own)
router.add_api_route("/notifications/unread-count", n.unread_count, methods=["GET"],
                     response_model=UnreadCountResponse, dependencies=own)
router.add_api_route("/notifications/read", n.mark_read, methods=["POST"], response_model=NotificationChangeResponse,
                     dependencies=own)
router.add_api_route("/notifications/unread", n.mark_unread, methods=["POST"],
                     response_model=NotificationChangeResponse, dependencies=own)
router.add_api_route("/notifications/dismiss", n.dismiss, methods=["POST"], response_model=NotificationChangeResponse,
                     dependencies=own)
router.add_api_route("/notifications/{notification_id}", n.dismiss_one, methods=["DELETE"],
                     response_model=NotificationChangeResponse, dependencies=own)

# PipaOps Contact page: every signed-in user can send an inquiry (rate limited per user).
router.add_api_route("/vendor-inquiries", i.submit_inquiry, methods=["POST"], status_code=201,
                     response_model=InquiryResponse, dependencies=own)

PUBLIC_PATHS: set[str] = set()
