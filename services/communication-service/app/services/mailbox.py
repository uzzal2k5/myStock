"""Integrated mailbox: compose with attachments (SMTP), inbox sync (IMAP), record linking."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from common_errors import BadRequestError, NotFoundError, UpstreamServiceError

from app.models.email import EmailRecord
from app.services.repositories.interfaces import CommunicationUnitOfWork
from app.models.email_enums import Direction, EmailCategory, EmailStatus
from app.services.attachment_policy import display_name, is_blocked, stored_name
from app.services.message_codec import OutboundAttachment, build_message, parse_message
from app.services.ports import AttachmentStorage, EmailIndexer, MailboxReader, MailTransport


class Mailbox:
    def __init__(self, uow_factory: Callable[[uuid.UUID], CommunicationUnitOfWork], transport: MailTransport,
                 reader: MailboxReader, storage: AttachmentStorage, *, max_attachment_bytes: int,
                 max_attachments: int, imap_fetch_limit: int = 50, indexer: EmailIndexer | None = None):
        self.uow_factory = uow_factory
        self.transport = transport
        self.reader = reader
        self.storage = storage
        self.max_attachment_bytes = max_attachment_bytes
        self.max_attachments = max_attachments
        self.imap_fetch_limit = imap_fetch_limit
        self.indexer = indexer

    async def _indexed(self, record: EmailRecord) -> None:
        if self.indexer is not None:
            await self.indexer.email_stored(record)

    async def list(self, tenant_id: uuid.UUID, offset: int, limit: int, filters: dict[str, Any]):
        async with self.uow_factory(tenant_id) as uow:
            return await uow.emails.list(offset, limit, {k: v for k, v in filters.items() if v is not None})

    async def get(self, tenant_id: uuid.UUID, email_id: uuid.UUID) -> EmailRecord:
        async with self.uow_factory(tenant_id) as uow:
            email = await uow.emails.get(email_id)
        if email is None:
            raise NotFoundError("Email not found")
        return email

    async def _store_attachments(self, tenant_id: uuid.UUID, files: list[OutboundAttachment]) -> list[dict]:
        metas = []
        for f in files:
            name = stored_name(f.filename)
            await self.storage.save(tenant_id, name, f.data)
            metas.append({"file_id": str(uuid.uuid4()), "original_name": f.filename, "stored_name": name,
                          "content_type": f.content_type, "size_bytes": len(f.data)})
        return metas

    async def send(self, tenant_id: uuid.UUID, *, to: list[str], cc: list[str], subject: str,
                   body_text: str | None, body_html: str | None = None,
                   attachments: list[OutboundAttachment] | None = None, linked_module: str | None = None,
                   linked_record_id: uuid.UUID | None = None, actor: uuid.UUID | None = None,
                   category: str = EmailCategory.MANUAL.value, raise_on_failure: bool = True,
                   reply_to: str | None = None) -> EmailRecord:
        attachments = attachments or []
        if not to:
            raise BadRequestError("At least one recipient is required")
        if len(attachments) > self.max_attachments:
            raise BadRequestError(f"At most {self.max_attachments} attachments are allowed")
        clean: list[OutboundAttachment] = []
        for att in attachments:
            name = display_name(att.filename)
            if is_blocked(name):
                raise BadRequestError(f"Attachment type not allowed: {name}")
            if len(att.data) > self.max_attachment_bytes:
                raise BadRequestError(f"Attachment {name} exceeds {self.max_attachment_bytes} bytes")
            clean.append(OutboundAttachment(name, att.content_type or "application/octet-stream", att.data))

        # Mail a person sends from the mailbox may use their own SMTP server; system mail never does.
        smtp_user = actor if category == EmailCategory.MANUAL.value else None
        sender = await self.transport.sender_address(tenant_id, smtp_user)
        link = (linked_module, linked_record_id) if linked_module and linked_record_id else None
        try:
            message = build_message(sender=sender, to=to, cc=cc, subject=subject, body_text=body_text,
                                    body_html=body_html, attachments=clean, link=link, reply_to=reply_to)
        except ValueError as exc:  # header injection, malformed address
            raise BadRequestError(f"Invalid message: {exc}") from exc
        record = EmailRecord(tenant_id=tenant_id, direction=Direction.OUTBOUND.value, sender=sender,
                             subject=subject, recipients=to, cc=cc, body_text=body_text, body_html=body_html,
                             message_id=str(message["Message-ID"]), category=category, created_by=actor)
        try:
            record.link(linked_module, linked_record_id)
        except ValueError as exc:
            raise BadRequestError(str(exc)) from exc
        record.attachments = await self._store_attachments(tenant_id, clean)
        error: Exception | None = None
        try:
            await self.transport.send(tenant_id, message, smtp_user)
            record.mark_sent()
        except Exception as exc:  # SMTP failure is recorded, then surfaced
            record.mark_failed(str(exc))
            error = exc
        async with self.uow_factory(tenant_id) as uow:
            await uow.emails.add(record)
        await self._indexed(record)
        if error is not None and raise_on_failure:
            raise UpstreamServiceError(f"SMTP delivery failed: {error}") from error
        return record

    async def sync_inbox(self, tenant_id: uuid.UUID) -> dict[str, int]:
        raws = await self.reader.fetch_unseen(tenant_id, self.imap_fetch_limit)
        stored = skipped = 0
        for raw in raws:
            parsed = parse_message(raw)
            async with self.uow_factory(tenant_id) as uow:
                if parsed.message_id and await uow.emails.get_by_message_ids([parsed.message_id]):
                    skipped += 1
                    continue
                link = parsed.link
                if link is None:  # inherit link from the outbound message this replies to
                    refs = [r for r in [parsed.in_reply_to, *parsed.references] if r]
                    for parent in await uow.emails.get_by_message_ids(refs) if refs else []:
                        if parent.linked_module and parent.linked_record_id:
                            link = (parent.linked_module, parent.linked_record_id)
                            break
                record = EmailRecord(
                    tenant_id=tenant_id, direction=Direction.INBOUND.value, sender=parsed.sender,
                    subject=parsed.subject, recipients=parsed.recipients, cc=parsed.cc,
                    body_text=parsed.body_text, body_html=parsed.body_html, message_id=parsed.message_id,
                    in_reply_to=parsed.in_reply_to, status=EmailStatus.RECEIVED.value,
                    category=EmailCategory.INBOX.value, sent_received_at=parsed.date)
                if link:
                    record.link(*link)
                safe = [OutboundAttachment(display_name(a.filename), a.content_type, a.data)
                        for a in parsed.attachments if len(a.data) <= self.max_attachment_bytes]
                record.attachments = await self._store_attachments(tenant_id, safe)
                await uow.emails.add(record)
                stored += 1
            await self._indexed(record)
        return {"fetched": len(raws), "stored": stored, "duplicates": skipped,
                "synced_at": int(datetime.now(timezone.utc).timestamp())}

    async def link(self, tenant_id: uuid.UUID, email_id: uuid.UUID, module: str | None,
                   record_id: uuid.UUID | None) -> EmailRecord:
        async with self.uow_factory(tenant_id) as uow:
            email = await uow.emails.get(email_id)
            if email is None:
                raise NotFoundError("Email not found")
            try:
                email.link(module, record_id)
            except ValueError as exc:
                raise BadRequestError(str(exc)) from exc
            await uow.emails.update(email)
        return email

    async def attachment(self, tenant_id: uuid.UUID, email_id: uuid.UUID, file_id: str) -> tuple[Path, dict]:
        email = await self.get(tenant_id, email_id)
        meta = next((a for a in email.attachments if a["file_id"] == file_id), None)
        if meta is None:
            raise NotFoundError("Attachment not found")
        return await self.storage.path_for(tenant_id, meta["stored_name"]), meta
