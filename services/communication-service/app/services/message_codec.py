"""Builds outbound RFC 5322 messages and parses inbound ones (stdlib ``email`` only)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses, make_msgid, parsedate_to_datetime
from datetime import datetime, timezone

LINK_HEADER = "X-ITInv-Link"


@dataclass
class OutboundAttachment:
    filename: str
    content_type: str
    data: bytes


def build_message(*, sender: str, to: list[str], cc: list[str], subject: str, body_text: str | None,
                  body_html: str | None = None, attachments: list[OutboundAttachment] | None = None,
                  link: tuple[str, uuid.UUID] | None = None, reply_to: str | None = None) -> EmailMessage:
    msg = EmailMessage(policy=policy.SMTP)  # SMTP policy rejects CR/LF header injection
    msg["From"] = sender
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    domain = sender.rsplit("@", 1)[-1] if "@" in sender else None
    msg["Message-ID"] = make_msgid(domain=domain)
    if link:
        msg[LINK_HEADER] = f"{link[0]}:{link[1]}"
    msg.set_content(body_text or "")
    if body_html:
        msg.add_alternative(body_html, subtype="html")
    for att in attachments or []:
        maintype, _, subtype = att.content_type.partition("/")
        msg.add_attachment(att.data, maintype=maintype or "application", subtype=subtype or "octet-stream",
                           filename=att.filename)
    return msg


@dataclass
class ParsedEmail:
    message_id: str | None
    in_reply_to: str | None
    references: list[str]
    sender: str
    recipients: list[str]
    cc: list[str]
    subject: str
    body_text: str | None
    body_html: str | None
    date: datetime
    link: tuple[str, uuid.UUID] | None
    attachments: list[OutboundAttachment] = field(default_factory=list)


def _addresses(values: list[str]) -> list[str]:
    return [addr for _, addr in getaddresses(values) if addr]


def parse_message(raw: bytes) -> ParsedEmail:
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    text_part = msg.get_body(preferencelist=("plain",))
    html_part = msg.get_body(preferencelist=("html",))
    attachments = []
    for part in msg.iter_attachments():
        payload = part.get_payload(decode=True) or b""
        attachments.append(OutboundAttachment(part.get_filename() or "attachment", part.get_content_type(), payload))
    try:
        date = parsedate_to_datetime(msg["Date"]) if msg["Date"] else datetime.now(timezone.utc)
    except (TypeError, ValueError):
        date = datetime.now(timezone.utc)
    link = None
    if raw_link := msg.get(LINK_HEADER):
        module, _, rid = str(raw_link).partition(":")
        try:
            link = (module, uuid.UUID(rid))
        except ValueError:
            link = None
    senders = _addresses([str(msg.get("From", ""))])
    return ParsedEmail(
        message_id=str(msg["Message-ID"]).strip() if msg["Message-ID"] else None,
        in_reply_to=str(msg["In-Reply-To"]).strip() if msg["In-Reply-To"] else None,
        references=str(msg.get("References", "")).split(),
        sender=senders[0] if senders else "unknown",
        recipients=_addresses([str(v) for v in msg.get_all("To", [])]),
        cc=_addresses([str(v) for v in msg.get_all("Cc", [])]),
        subject=str(msg.get("Subject", ""))[:998],
        body_text=text_part.get_content() if text_part else None,
        body_html=html_part.get_content() if html_part else None,
        date=date, link=link, attachments=attachments,
    )
