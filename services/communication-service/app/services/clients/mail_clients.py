"""SMTP (aiosmtplib) and IMAP (imaplib in a worker thread) adapters driven by tenant settings.

Settings category ``smtp``: host, port, username, password (secret), security (starttls|ssl|none),
from_address, from_name, allow_user_override. When the tenant allows it, a user's own server in
category ``user_smtp.<user_id>`` is used for mail that user sends; system mail (alerts,
notifications) always goes through the tenant's global SMTP. Category ``imap``: host, port, username, password (secret), security (ssl|starttls|none),
mailbox (default INBOX).
"""

from __future__ import annotations

import asyncio
import imaplib
import ssl
import uuid
from email.message import EmailMessage

import aiosmtplib
from email.utils import formataddr

from dynamic_config import DynamicConfigManager, user_smtp_category


class SmtpTransport:
    def __init__(self, config: DynamicConfigManager, timeout: float = 20.0):
        self.config = config
        self.timeout = timeout

    async def effective_settings(self, tenant_id: uuid.UUID, user_id: uuid.UUID | None = None) -> dict[str, str]:
        """Global tenant SMTP, or the user's own server when the tenant allows personal SMTP."""
        tenant = await self.config.get_category(tenant_id, "smtp")
        if user_id is not None and tenant.get("allow_user_override", "false").lower() == "true":
            own = await self.config.get_category(tenant_id, user_smtp_category(user_id))
            if own.get("host") and own.get("from_address"):
                return own
        if not tenant.get("host") or not tenant.get("from_address"):
            return await self.config.require_category(tenant_id, "smtp", ["host", "from_address"])
        return tenant

    async def sender_address(self, tenant_id: uuid.UUID, user_id: uuid.UUID | None = None) -> str:
        values = await self.effective_settings(tenant_id, user_id)
        if values.get("from_name"):
            return formataddr((values["from_name"], values["from_address"]))
        return values["from_address"]

    async def send(self, tenant_id: uuid.UUID, message: EmailMessage, user_id: uuid.UUID | None = None) -> None:
        s = await self.effective_settings(tenant_id, user_id)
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
