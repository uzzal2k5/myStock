"""SMTP (aiosmtplib) and IMAP (imaplib in a worker thread) adapters driven by tenant settings.

Settings category ``smtp``: host, port, username, password (secret), security (starttls|ssl|none),
from_address. Category ``imap``: host, port, username, password (secret), security (ssl|starttls|none),
mailbox (default INBOX).
"""

from __future__ import annotations

import asyncio
import imaplib
import ssl
import uuid
from email.message import EmailMessage

import aiosmtplib
from dynamic_config import DynamicConfigManager


class SmtpTransport:
    def __init__(self, config: DynamicConfigManager, timeout: float = 20.0):
        self.config = config
        self.timeout = timeout

    async def sender_address(self, tenant_id: uuid.UUID) -> str:
        values = await self.config.require_category(tenant_id, "smtp", ["host", "from_address"])
        return values["from_address"]

    async def send(self, tenant_id: uuid.UUID, message: EmailMessage) -> None:
        s = await self.config.require_category(tenant_id, "smtp", ["host", "from_address"])
        security = s.get("security", "starttls").lower()
        await aiosmtplib.send(
            message,
            hostname=s["host"],
            port=int(s.get("port") or (465 if security == "ssl" else 587)),
            username=s.get("username") or None,
            password=s.get("password") or None,
            use_tls=security == "ssl",
            start_tls=True if security == "starttls" else False,
            timeout=self.timeout,
            tls_context=ssl.create_default_context(),
        )


class ImapReader:
    def __init__(self, config: DynamicConfigManager, timeout: float = 30.0):
        self.config = config
        self.timeout = timeout

    async def fetch_unseen(self, tenant_id: uuid.UUID, limit: int) -> list[bytes]:
        s = await self.config.require_category(tenant_id, "imap", ["host", "username", "password"])
        return await asyncio.to_thread(self._fetch, s, limit)

    def _fetch(self, s: dict[str, str], limit: int) -> list[bytes]:
        security = s.get("security", "ssl").lower()
        port = int(s.get("port") or (993 if security == "ssl" else 143))
        ctx = ssl.create_default_context()
        if security == "ssl":
            conn = imaplib.IMAP4_SSL(s["host"], port, ssl_context=ctx, timeout=self.timeout)
        else:
            conn = imaplib.IMAP4(s["host"], port, timeout=self.timeout)
            if security == "starttls":
                conn.starttls(ssl_context=ctx)
        try:
            conn.login(s["username"], s["password"])
            conn.select(s.get("mailbox") or "INBOX")
            status, data = conn.uid("search", None, "UNSEEN")
            if status != "OK":
                return []
            uids = data[0].split()[:limit]
            messages = []
            for uid in uids:
                status, parts = conn.uid("fetch", uid, "(RFC822)")
                if status == "OK" and parts and isinstance(parts[0], tuple):
                    messages.append(parts[0][1])
            return messages
        finally:
            try:
                conn.logout()
            except Exception:  # pragma: no cover
                pass
