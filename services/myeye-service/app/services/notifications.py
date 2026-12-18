"""Notification channels (email, Slack, Microsoft Teams, generic webhook) for incident events.

Channel targets (addresses, webhook URLs that embed secrets) are encrypted at rest with Fernet and
never returned by the API in full.
"""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any
from urllib.parse import urlparse

import httpx
from common_errors import BadRequestError, ConflictError, NotFoundError
from cryptography.fernet import Fernet
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models.db.tables import notification_channels
from app.services import audit

log = logging.getLogger("myeye.notify")
SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}


def mask_target(kind: str, target: str) -> str:
    if kind == "email":
        names = [t.strip() for t in target.split(",") if t.strip()]
        return ", ".join(n[:2] + "***@" + n.split("@")[-1] if "@" in n else "***" for n in names)
    host = urlparse(target).hostname or "?"
    return f"https://{host}/***"  # hardcoding: allow - masked display, not a target


def validate_target(kind: str, target: str) -> str:
    target = target.strip()
    if kind == "email":
        names = [t.strip() for t in target.split(",") if t.strip()]
        if not names or any("@" not in n or " " in n for n in names):
            raise BadRequestError("Email channel needs one or more comma-separated addresses")
        return ", ".join(names)
    parsed = urlparse(target)
    if parsed.scheme != "https" or not parsed.hostname:
        raise BadRequestError("Webhook channels need an https:// URL")
    return target


class Notifier:
    def __init__(self, engine: AsyncEngine, encryption_key: str, http: httpx.AsyncClient, *,
                 smtp: dict[str, Any], public_url: str | None):
        self.engine = engine
        self.fernet = Fernet(encryption_key.encode())
        self.http = http
        self.smtp = smtp
        self.public_url = (public_url or "").rstrip("/")
        self._tasks: set[asyncio.Task] = set()

    # ---- channel management -------------------------------------------------------------------
    def _row(self, row: Any) -> dict[str, Any]:
        target = self.fernet.decrypt(row["target_enc"].encode()).decode()
        return {"id": row["id"], "name": row["name"], "kind": row["kind"], "min_severity": row["min_severity"],
                "enabled": row["enabled"], "target_masked": mask_target(row["kind"], target),
                "created_at": row["created_at"], "updated_at": row["updated_at"]}

    async def list_channels(self) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            rows = (await conn.execute(select(notification_channels).order_by(notification_channels.c.name))
                    ).mappings().all()
        return [self._row(r) for r in rows]

    async def create_channel(self, actor: dict[str, Any], *, name: str, kind: str, target: str,
                             min_severity: str, enabled: bool) -> dict[str, Any]:
        target = validate_target(kind, target)
        now = datetime.now(timezone.utc)
        values = dict(id=uuid.uuid4(), name=name.strip(), kind=kind, min_severity=min_severity, enabled=enabled,
                      target_enc=self.fernet.encrypt(target.encode()).decode(), created_at=now, updated_at=now)
        try:
            async with self.engine.begin() as conn:
                await conn.execute(notification_channels.insert().values(**values))
                await audit.record(conn, actor=actor["username"], actor_role=actor["role"],
                                   action="channel.create", target=values["name"],
                                   detail={"kind": kind, "min_severity": min_severity, "enabled": enabled})
        except IntegrityError as exc:
            raise ConflictError("A channel with this name already exists") from exc
        return self._row(values)

    async def update_channel(self, actor: dict[str, Any], channel_id: uuid.UUID,
                             changes: dict[str, Any]) -> dict[str, Any]:
        async with self.engine.begin() as conn:
            row = (await conn.execute(select(notification_channels).where(
                notification_channels.c.id == channel_id))).mappings().first()
            if row is None:
                raise NotFoundError("Channel not found")
            values: dict[str, Any] = {k: changes[k] for k in ("min_severity", "enabled") if changes.get(k) is not None}
            if changes.get("target"):
                values["target_enc"] = self.fernet.encrypt(validate_target(row["kind"], changes["target"]).encode()
                                                           ).decode()
            values["updated_at"] = datetime.now(timezone.utc)
            await conn.execute(update(notification_channels).where(notification_channels.c.id == channel_id)
                               .values(**values))
            await audit.record(conn, actor=actor["username"], actor_role=actor["role"], action="channel.update",
                               target=row["name"], detail={"changed": sorted(k for k in values if k != "updated_at"
                                                                             and k != "target_enc")
                                                           + (["target"] if "target_enc" in values else [])})
        return self._row(dict(row) | values)

    async def delete_channel(self, actor: dict[str, Any], channel_id: uuid.UUID) -> None:
        async with self.engine.begin() as conn:
            row = (await conn.execute(delete(notification_channels).where(notification_channels.c.id == channel_id)
                                      .returning(notification_channels.c.name))).first()
            if row is None:
                raise NotFoundError("Channel not found")
            await audit.record(conn, actor=actor["username"], actor_role=actor["role"], action="channel.delete",
                               target=row[0])

    # ---- delivery ---------------------------------------------------------------------------------
    def notify_later(self, event: dict[str, Any]) -> None:
        """Fire-and-forget delivery so probes and webhooks never wait on a slow channel."""
        task = asyncio.create_task(self.notify(event))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    async def notify(self, event: dict[str, Any], channel_id: uuid.UUID | None = None) -> list[dict[str, Any]]:
        rank = SEVERITY_RANK.get(event.get("severity", "warning"), 1)
        stmt = select(notification_channels)
        if channel_id:
            stmt = stmt.where(notification_channels.c.id == channel_id)
        else:
            stmt = stmt.where(notification_channels.c.enabled.is_(True))
        async with self.engine.connect() as conn:
            rows = (await conn.execute(stmt)).mappings().all()
        results = []
        for row in rows:
            if channel_id is None and SEVERITY_RANK[row["min_severity"]] > rank:
                continue
            target = self.fernet.decrypt(row["target_enc"].encode()).decode()
            try:
                await self._deliver(row["kind"], target, event)
                results.append({"channel": row["name"], "ok": True})
            except Exception as exc:  # noqa: BLE001 - a failing channel must not stop the others
                log.warning("notification_failed", extra={"channel": row["name"], "error": type(exc).__name__})
                results.append({"channel": row["name"], "ok": False, "error": type(exc).__name__})
        return results

    def _text(self, event: dict[str, Any]) -> tuple[str, str]:
        verb = {"incident.opened": "OPEN", "incident.resolved": "RESOLVED", "incident.acknowledged": "ACK",
                "test": "TEST"}.get(event["kind"], event["kind"])
        subject = f"[myEye {verb}] [{event.get('severity', 'info').upper()}] {event.get('title', '')}"
        lines = [subject, "", event.get("summary") or ""]
        if event.get("component"):
            lines.append(f"Component: {event['component']}")
        if event.get("incident_id") and self.public_url:
            lines.append(f"Details: {self.public_url}/#/incidents/{event['incident_id']}")
        return subject, "\n".join(line for line in lines if line is not None)

    async def _deliver(self, kind: str, target: str, event: dict[str, Any]) -> None:
        subject, body = self._text(event)
        if kind == "email":
            await asyncio.to_thread(self._send_email, [t.strip() for t in target.split(",")], subject, body)
            return
        if kind == "slack":
            payload: dict[str, Any] = {"text": body}
        elif kind == "teams":
            payload = {"type": "message", "attachments": [{
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": {"type": "AdaptiveCard", "version": "1.4", "$schema":
                            "http://adaptivecards.io/schemas/adaptive-card.json",  # hardcoding: allow - schema id
                            "body": [{"type": "TextBlock", "text": subject, "weight": "Bolder", "wrap": True},
                                     {"type": "TextBlock", "text": event.get("summary") or "", "wrap": True}]}}]}
        else:
            payload = {"source": "myEye", **{k: (str(v) if isinstance(v, (uuid.UUID, datetime)) else v)
                                              for k, v in event.items()}}
        resp = await self.http.post(target, json=payload, timeout=10)
        resp.raise_for_status()

    def _send_email(self, to: list[str], subject: str, body: str) -> None:
        if not self.smtp.get("host") or not self.smtp.get("from"):
            raise RuntimeError("SMTP is not configured (MYEYE_SMTP_HOST / MYEYE_SMTP_FROM)")
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = subject, self.smtp["from"], ", ".join(to)
        msg.set_content(body)
        with smtplib.SMTP(self.smtp["host"], self.smtp["port"], timeout=15) as smtp:
            if self.smtp.get("starttls"):
                smtp.starttls(context=ssl.create_default_context())
            if self.smtp.get("username"):
                smtp.login(self.smtp["username"], self.smtp.get("password") or "")
            smtp.send_message(msg)
