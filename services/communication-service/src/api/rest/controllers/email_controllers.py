from __future__ import annotations

import math
import uuid

from common_errors import BadRequestError
from fastapi import Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import EmailStr, TypeAdapter, ValidationError
from tenant_auth import AuthContext, get_auth_context

from ....application.services.message_codec import OutboundAttachment
from ....application.use_cases.mailbox import Mailbox
from ....application.use_cases.notifications import ExpirationAlertWorker
from ....domain.value_objects.email_enums import Direction, LinkedModule
from tenant_db import PageParams
from ..dtos.email_dtos import (
    AlertRunResponse,
    EmailPage,
    EmailResponse,
    EmailSendResponse,
    LinkRequest,
    SyncInboxResponse,
)
from ..middlewares.dependencies import alert_worker, mailbox

_EMAIL = TypeAdapter(EmailStr)


def _addresses(raw: str | None, field: str) -> list[str]:
    out = []
    for part in (raw or "").replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(_EMAIL.validate_python(part))
        except ValidationError as exc:
            raise BadRequestError(f"Invalid address in '{field}': {part}") from exc
    if len(out) > 100:
        raise BadRequestError(f"Too many addresses in '{field}'")
    return out


async def list_emails(q: str | None = Query(None, max_length=100), direction: Direction | None = None,
                      linked_module: LinkedModule | None = None, linked_record_id: uuid.UUID | None = None,
                      p: PageParams = Depends(), ctx: AuthContext = Depends(get_auth_context),
                      uc: Mailbox = Depends(mailbox)) -> EmailPage:
    items, total = await uc.list(ctx.tenant_id, p.offset, p.limit, {
        "q": q, "direction": direction.value if direction else None,
        "linked_module": linked_module.value if linked_module else None, "linked_record_id": linked_record_id})
    return EmailPage(items=[EmailResponse.model_validate(e) for e in items], total=total, page=p.page,
                     limit=p.limit, pages=math.ceil(total / p.limit) if total else 0)


async def get_email(email_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                    uc: Mailbox = Depends(mailbox)) -> EmailResponse:
    return EmailResponse.model_validate(await uc.get(ctx.tenant_id, email_id))


async def send_email(to: str = Form(..., max_length=10_000), subject: str = Form(..., max_length=998),
                     body_text: str = Form("", max_length=1_000_000), body_html: str | None = Form(None),
                     cc: str | None = Form(None, max_length=10_000), linked_module: LinkedModule | None = Form(None),
                     linked_record_id: uuid.UUID | None = Form(None),
                     attachments: list[UploadFile] = File(default_factory=list),
                     ctx: AuthContext = Depends(get_auth_context), uc: Mailbox = Depends(mailbox)) -> EmailSendResponse:
    files = []
    for upload in attachments:
        data = await upload.read(uc.max_attachment_bytes + 1)
        files.append(OutboundAttachment(upload.filename or "attachment",
                                        upload.content_type or "application/octet-stream", data))
    record = await uc.send(ctx.tenant_id, to=_addresses(to, "to"), cc=_addresses(cc, "cc"), subject=subject,
                           body_text=body_text, body_html=body_html, attachments=files,
                           linked_module=linked_module.value if linked_module else None,
                           linked_record_id=linked_record_id, actor=ctx.user_id)
    return EmailSendResponse(email_id=record.email_id, direction=record.direction, status=record.status,
                             subject=record.subject, linked_module=record.linked_module,
                             linked_record_id=record.linked_record_id, sent_received_at=record.sent_received_at)


async def sync_inbox(ctx: AuthContext = Depends(get_auth_context), uc: Mailbox = Depends(mailbox)) -> SyncInboxResponse:
    return SyncInboxResponse(**await uc.sync_inbox(ctx.tenant_id))


async def link_email(email_id: uuid.UUID, body: LinkRequest, ctx: AuthContext = Depends(get_auth_context),
                     uc: Mailbox = Depends(mailbox)) -> EmailResponse:
    module = body.linked_module.value if body.linked_module else None
    return EmailResponse.model_validate(await uc.link(ctx.tenant_id, email_id, module, body.linked_record_id))


async def download_attachment(email_id: uuid.UUID, file_id: str, ctx: AuthContext = Depends(get_auth_context),
                              uc: Mailbox = Depends(mailbox)) -> FileResponse:
    path, meta = await uc.attachment(ctx.tenant_id, email_id, file_id)
    return FileResponse(path, media_type="application/octet-stream", filename=meta["original_name"])


async def run_alerts_for_tenant(ctx: AuthContext = Depends(get_auth_context),
                                worker: ExpirationAlertWorker = Depends(alert_worker)) -> AlertRunResponse:
    sent = await worker.process_tenant(ctx.tenant_id)
    return AlertRunResponse(tenants=1, digests_sent=int(sent))
