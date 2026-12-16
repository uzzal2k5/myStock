import uuid

import pytest

from src.application.services.attachment_policy import display_name, is_blocked, stored_name
from src.application.services.message_codec import OutboundAttachment, build_message, parse_message
from src.application.use_cases.notifications import render_digest


def test_build_and_parse_roundtrip():
    rid = uuid.uuid4()
    msg = build_message(sender="it@acme.com", to=["a@acme.com"], cc=["b@acme.com"], subject="Hello",
                        body_text="plain", body_html="<b>html</b>",
                        attachments=[OutboundAttachment("q.pdf", "application/pdf", b"%PDF")], link=("tasks", rid))
    parsed = parse_message(bytes(msg))
    assert parsed.sender == "it@acme.com" and parsed.recipients == ["a@acme.com"] and parsed.cc == ["b@acme.com"]
    assert parsed.link == ("tasks", rid) and parsed.body_html.strip() == "<b>html</b>"
    assert parsed.attachments[0].data == b"%PDF" and parsed.message_id.endswith("@acme.com>")


def test_header_injection_rejected():
    with pytest.raises(ValueError):
        build_message(sender="it@acme.com", to=["a@acme.com"], cc=[], subject="x\nBcc: evil@x.com", body_text="")


def test_attachment_policy():
    assert display_name("../../a/b/c.txt") == "c.txt"
    assert is_blocked("payload.EXE") and not is_blocked("quote.pdf")
    assert stored_name("quote.pdf").endswith(".pdf") and stored_name("noext").endswith(".bin")


def test_digest_escapes_html():
    text, html = render_digest([{"title": "<script>", "kind": "ssl_tls", "expiry_date": "2027-01-05",
                                 "days_remaining": 3}], 30)
    assert "<script>" not in html and "&lt;script&gt;" in html and "<script>" in text
