"""Event-driven notifications: task assignment emails and the expiration alert digest worker."""

from __future__ import annotations

import html
import logging
import uuid
from typing import Any

from redis.asyncio import Redis

from app.models.email_enums import EmailCategory, LinkedModule
from app.services.ports import DirectoryClient, InventoryClient, TenantSettings
from app.services.mailbox import Mailbox
from app.services.notification_center import NotificationCenter
from app.models.notification import NotificationCategory, Severity

logger = logging.getLogger(__name__)


class TaskAssignmentNotifier:
    def __init__(self, mailbox: Mailbox, directory: DirectoryClient, center: NotificationCenter | None = None):
        self.mailbox = mailbox
        self.directory = directory
        self.center = center

    async def handle(self, tenant_id: uuid.UUID, payload: dict[str, Any]) -> bool:
        assignee = payload.get("assigned_to")
        if not assignee:
            return False
        if self.center is not None:
            # In-app first: the bell works even when the person has no mailbox or SMTP is down.
            title = str(payload.get("title") or "Task")
            priority = payload.get("priority")
            await self.center.notify(
                tenant_id, [uuid.UUID(assignee)], f"Task assigned: {title}"[:250],
                body=f"Priority {priority}. Due {payload.get('due_date') or 'no due date'}." if priority else None,
                category=NotificationCategory.TASK.value,
                severity=Severity.WARNING.value if priority in ("high", "critical") else Severity.INFO.value,
                link="/modules/tasks")
        email = await self.directory.user_email(tenant_id, uuid.UUID(assignee))
        if not email:
            logger.warning("task_assignee_without_email", extra={"task_id": payload.get("task_id")})
            return False
        title = payload.get("title", "Task")
        due = payload.get("due_date") or "no due date"
        body = (f"You have been assigned a task.\n\nTitle: {title}\nPriority: {payload.get('priority')}\n"
                f"Due: {due}\n\n{payload.get('description') or ''}")
        await self.mailbox.send(tenant_id, to=[email], cc=[], subject=f"[Task assigned] {title}"[:250],
                                body_text=body, linked_module=LinkedModule.TASK.value,
                                linked_record_id=uuid.UUID(payload["task_id"]),
                                category=EmailCategory.TASK_NOTIFICATION.value, raise_on_failure=False)
        return True


def render_digest(items: list[dict[str, Any]], days: int) -> tuple[str, str]:
    rows = "".join(
        f"<tr><td>{html.escape(str(i['title']))}</td><td>{html.escape(str(i['kind']))}</td>"
        f"<td>{html.escape(str(i['expiry_date']))}</td><td>{int(i['days_remaining'])}</td></tr>" for i in items)
    html_body = (f"<h2>{len(items)} item(s) expire within {days} days</h2>"
                 "<table border='1' cellpadding='4'><tr><th>Item</th><th>Type</th><th>Expires</th>"
                 f"<th>Days left</th></tr>{rows}</table>")
    text = "\n".join(f"- {i['title']} ({i['kind']}) expires {i['expiry_date']} [{i['days_remaining']}d]" for i in items)
    return f"{len(items)} item(s) expire within {days} days:\n{text}", html_body


class ExpirationAlertWorker:
    """Sequence Flow 2: scan each tenant, update the expiring counter, send a deduplicated digest."""

    def __init__(self, mailbox: Mailbox, directory: DirectoryClient, inventory: InventoryClient,
                 settings: TenantSettings, redis: Redis, dedup_seconds: int = 86400,
                 center: NotificationCenter | None = None):
        self.center = center
        self.mailbox = mailbox
        self.directory = directory
        self.inventory = inventory
        self.settings = settings
        self.redis = redis
        self.dedup_seconds = dedup_seconds

    async def run_once(self) -> dict[str, int]:
        sent = 0
        tenants = await self.directory.active_tenant_ids()
        for tenant_id in tenants:
            try:
                sent += int(await self.process_tenant(tenant_id))
            except Exception:  # one tenant's broken SMTP must not stop the others
                logger.exception("expiry_alert_tenant_failed", extra={"tenant": str(tenant_id)})
        return {"tenants": len(tenants), "digests_sent": sent}

    async def process_tenant(self, tenant_id: uuid.UUID) -> bool:
        alerts = await self.settings.get_category(tenant_id, "alerts")
        days = int(alerts.get("expiry_warning_days") or 30)
        recipients = [r.strip() for r in (alerts.get("notification_emails") or "").split(",") if r.strip()]
        items = await self.inventory.expiring(tenant_id, days)
        await self.redis.set(f"tenant:{tenant_id}:counts:expiring_30d", len(items))
        if not items or not recipients:
            return False
        lock = f"tenant:{tenant_id}:alerts:daily_expiry_sent"
        if not await self.redis.set(lock, "1", ex=self.dedup_seconds, nx=True):
            return False  # already sent within the dedup window
        text, html_body = render_digest(items, days)
        try:
            await self.mailbox.send(tenant_id, to=recipients, cc=[], subject=f"[Action required] {len(items)} "
                                    f"IT items expire within {days} days", body_text=text, body_html=html_body,
                                    category=EmailCategory.EXPIRY_ALERT.value)
        except Exception:
            await self.redis.delete(lock)  # allow a retry on the next run
            raise
        await self._notify_in_app(tenant_id, recipients, items, days)
        return True

    async def _notify_in_app(self, tenant_id: uuid.UUID, recipients: list[str], items: list[dict], days: int) -> None:
        """The alert recipients who have a myStock account also see the digest in their notification bell."""
        if self.center is None:
            return
        try:
            wanted = {r.lower() for r in recipients}
            users = [uuid.UUID(u["user_id"]) for u in await self.directory.active_users(tenant_id)
                     if str(u.get("email", "")).lower() in wanted]
            soonest = min(int(i.get("days_remaining", days)) for i in items)
            await self.center.notify(
                tenant_id, users, f"{len(items)} item(s) expire within {days} days",
                body=", ".join(str(i["title"]) for i in items[:5]) + (" …" if len(items) > 5 else ""),
                category=NotificationCategory.EXPIRY.value,
                severity=Severity.CRITICAL.value if soonest <= 7 else Severity.WARNING.value, link="/")
        except Exception:  # the email already went out; a missing bell entry must not fail the run
            logger.exception("expiry_in_app_notification_failed", extra={"tenant": str(tenant_id)})
