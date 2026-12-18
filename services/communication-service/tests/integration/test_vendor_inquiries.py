"""PipaOps Contact page inquiries: validation, storage under RLS, optional email, rate limit."""

import uuid

import pytest
from sqlalchemy import text
from tenant_auth.testing import make_auth_headers

from app.services.vendor_inquiries import InquiryDesk

from ..conftest import API

URL = f"{API}/vendor-inquiries"


def payload(**over):
    body = {"full_name": "Sarah Jenkins", "organization": "Acme Corp", "email": "sarah@acme.example",
            "mobile": "+1 (555) 010-0000", "service": "saas", "subject": "Request a demo of myStock",
            "message": "We would like a demo for 40 IT staff next month."}
    body.update(over)
    return body


async def _caller(env, tid=None):
    tid = tid or uuid.uuid4()
    uid = uuid.uuid4()
    return tid, uid, await make_auth_headers(env.tokens, env.redis, tenant_id=tid, user_id=uid, permissions=[])


@pytest.fixture
def container(env):
    c = env.app.state.container
    before = (c.inquiry_email, c.inquiry_hourly_limit)
    yield c
    c.inquiry_email, c.inquiry_hourly_limit = before
    env.transport.fail = False


async def _rows(env, tid):
    async with env.app.state.db.tenant_session(tid) as s:
        return (await s.execute(text("SELECT full_name, service, status, email_error, mobile FROM vendor_inquiries"))).all()


async def test_inquiry_is_stored_without_an_inquiry_mailbox(client, env, container):
    container.inquiry_email = None
    tid, _, h = await _caller(env)
    sent_before = len(env.transport.sent)
    r = await client.post(URL, headers=h, json=payload(mobile=""))
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "received" and r.json()["emailed"] is False
    assert len(env.transport.sent) == sent_before  # nothing mailed
    assert await _rows(env, tid) == [("Sarah Jenkins", "saas", "received", None, None)]
    # another tenant cannot see it (RLS)
    assert await _rows(env, uuid.uuid4()) == []


async def test_inquiry_is_emailed_with_reply_to_when_configured(client, env, container):
    container.inquiry_email = "inquiries@pipaops.example"
    tid, _, h = await _caller(env)
    r = await client.post(URL, headers=h, json=payload(service="security", subject="Audit readiness"))
    assert r.status_code == 201 and r.json()["status"] == "emailed" and r.json()["emailed"] is True
    sent_tid, message = env.transport.sent[-1]
    assert sent_tid == tid
    assert message["To"] == "inquiries@pipaops.example"
    assert message["Reply-To"] == "sarah@acme.example"
    assert message["Subject"] == "[myStock inquiry] Security & Compliance: Audit readiness"
    body = message.get_content()
    assert "Organisation:  Acme Corp" in body and "We would like a demo" in body and str(tid) in body
    # the mail is in the tenant's mailbox log as system mail
    emails = (await client.get(f"{API}/emails", headers=await make_auth_headers(
        env.tokens, env.redis, tenant_id=tid, permissions=["email:read"]))).json()
    assert emails["items"][0]["subject"].startswith("[myStock inquiry]")


async def test_inquiry_is_kept_when_smtp_fails(client, env, container):
    container.inquiry_email = "inquiries@pipaops.example"
    env.transport.fail = True
    tid, _, h = await _caller(env)
    r = await client.post(URL, headers=h, json=payload())
    assert r.status_code == 201 and r.json()["status"] == "email_failed"
    rows = await _rows(env, tid)
    assert rows[0][2] == "email_failed" and "smtp down" in rows[0][3]


async def test_inquiry_validation(client, env, container):
    _, _, h = await _caller(env)
    bad = [payload(full_name="S"), payload(email="not-an-email"), payload(mobile="call me"), payload(service="crypto"),
           payload(subject="Hi\nBcc: x@y.z"), payload(message="short"), payload(message="x" * 5001),
           {**payload(), "extra": 1}]
    for body in bad:
        r = await client.post(URL, headers=h, json=body)
        assert r.status_code == 422, body
    assert (await client.post(URL, json=payload())).status_code == 401


async def test_inquiries_are_rate_limited_per_user(client, env, container):
    container.inquiry_email, container.inquiry_hourly_limit = None, 2
    _, _, h = await _caller(env)
    assert [(await client.post(URL, headers=h, json=payload())).status_code for _ in range(3)] == [201, 201, 429]
    _, _, other = await _caller(env)
    assert (await client.post(URL, headers=other, json=payload())).status_code == 201


async def test_missing_smtp_settings_are_recorded_not_raised(env):
    from common_errors import ConfigurationMissingError

    class NoSmtp:
        async def send(self, *a, **k):
            raise ConfigurationMissingError("Settings missing in 'smtp': host")

    from app.models.inquiry import VendorInquiry
    stored = []

    class Uow:
        def __init__(self):
            self.inquiries = self

        async def add(self, inquiry):
            stored.append(inquiry)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

    desk = InquiryDesk(lambda tid: Uow(), NoSmtp(), env.redis, inquiry_email="inquiries@pipaops.example", hourly_limit=5)
    inquiry = await desk.submit(VendorInquiry(tenant_id=uuid.uuid4(), user_id=uuid.uuid4(), full_name="A B",
                                              organization="Org", email="a@b.example", service="other",
                                              subject="Hello", message="Hello there, team."))
    assert inquiry.status == "email_failed" and "smtp" in inquiry.email_error
    assert stored == [inquiry]
