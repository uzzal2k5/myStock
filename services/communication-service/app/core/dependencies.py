from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from redis.asyncio import Redis
from tenant_db import Database

from app.services.ports import (
    AttachmentStorage,
    DirectoryClient,
    EmailIndexer,
    InventoryClient,
    MailboxReader,
    MailTransport,
    TenantSettings,
)
from app.services.mailbox import Mailbox
from app.services.notification_center import NotificationCenter
from app.services.notifications import ExpirationAlertWorker, TaskAssignmentNotifier
from app.services.vendor_inquiries import InquiryDesk
from app.core.database import uow_factory


@dataclass
class Container:
    db: Database
    redis: Redis
    transport: MailTransport
    reader: MailboxReader
    storage: AttachmentStorage
    directory: DirectoryClient
    inventory: InventoryClient
    settings: TenantSettings
    indexer: EmailIndexer
    max_attachment_bytes: int
    max_attachments: int
    imap_fetch_limit: int
    dedup_seconds: int
    inquiry_email: str | None = None
    inquiry_hourly_limit: int = 5

    def mailbox(self) -> Mailbox:
        return Mailbox(uow_factory(self.db), self.transport, self.reader, self.storage,
                       max_attachment_bytes=self.max_attachment_bytes, max_attachments=self.max_attachments,
                       imap_fetch_limit=self.imap_fetch_limit, indexer=self.indexer)

    def notification_center(self) -> NotificationCenter:
        return NotificationCenter(uow_factory(self.db))

    def inquiry_desk(self) -> InquiryDesk:
        return InquiryDesk(uow_factory(self.db), self.mailbox(), self.redis, inquiry_email=self.inquiry_email,
                           hourly_limit=self.inquiry_hourly_limit)

    def task_notifier(self) -> TaskAssignmentNotifier:
        return TaskAssignmentNotifier(self.mailbox(), self.directory, self.notification_center())

    def alert_worker(self) -> ExpirationAlertWorker:
        return ExpirationAlertWorker(self.mailbox(), self.directory, self.inventory, self.settings, self.redis,
                                     self.dedup_seconds, center=self.notification_center())


def mailbox(request: Request) -> Mailbox:
    return request.app.state.container.mailbox()


def notification_center(request: Request) -> NotificationCenter:
    return request.app.state.container.notification_center()


def alert_worker(request: Request) -> ExpirationAlertWorker:
    return request.app.state.container.alert_worker()


def inquiry_desk(request: Request) -> InquiryDesk:
    return request.app.state.container.inquiry_desk()
