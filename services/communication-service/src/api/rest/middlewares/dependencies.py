from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from redis.asyncio import Redis
from tenant_db import Database

from ....application.services.ports import (
    AttachmentStorage,
    DirectoryClient,
    EmailIndexer,
    InventoryClient,
    MailboxReader,
    MailTransport,
    TenantSettings,
)
from ....application.use_cases.mailbox import Mailbox
from ....application.use_cases.notifications import ExpirationAlertWorker, TaskAssignmentNotifier
from ....infrastructure.database.db_connection import uow_factory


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

    def mailbox(self) -> Mailbox:
        return Mailbox(uow_factory(self.db), self.transport, self.reader, self.storage,
                       max_attachment_bytes=self.max_attachment_bytes, max_attachments=self.max_attachments,
                       imap_fetch_limit=self.imap_fetch_limit, indexer=self.indexer)

    def task_notifier(self) -> TaskAssignmentNotifier:
        return TaskAssignmentNotifier(self.mailbox(), self.directory)

    def alert_worker(self) -> ExpirationAlertWorker:
        return ExpirationAlertWorker(self.mailbox(), self.directory, self.inventory, self.settings, self.redis,
                                     self.dedup_seconds)


def mailbox(request: Request) -> Mailbox:
    return request.app.state.container.mailbox()


def alert_worker(request: Request) -> ExpirationAlertWorker:
    return request.app.state.container.alert_worker()
