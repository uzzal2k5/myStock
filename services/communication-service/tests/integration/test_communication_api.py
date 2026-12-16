import os
import uuid
from email.message import EmailMessage

from event_bus import Event, EventConsumer, EventPublisher

from app.services.consumers.task_assigned_consumer import register

from ..conftest import API, expiring_item, headers_with

PO_ID = "ff999999-8888-7777-6666-555555555555"


async def test_send_with_attachment_and_link(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    resp = await client.post(f"{API}/emails/send", headers=h, data={
        "to": "sales@cdw.com", "cc": "buyer@acme.com", "subject": "Quote Request for PO-2026-0891",
        "body_text": "Please send an updated quote.", "linked_module": "procurement", "linked_record_id": PO_ID},
        files=[("attachments", ("../../etc/passwd", b"specs", "text/plain"))])
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["direction"] == "outbound" and body["status"] == "sent"
    assert body["linked_module"] == "procurement" and body["linked_record_id"] == PO_ID
    _, msg = env.transport.sent[-1]
    assert msg["To"] == "sales@cdw.com" and msg["X-ITInv-Link"] == f"procurement:{PO_ID}"
    stored = os.listdir(os.path.join(env.root, str(tid)))
    assert len(stored) == 1 and "passwd" not in stored[0]

    detail = (await client.get(f"{API}/emails/{body['email_id']}", headers=h)).json()
    assert detail["attachments"][0]["original_name"] == "passwd"
    dl = await client.get(f"{API}/emails/{body['email_id']}/attachments/{detail['attachments'][0]['file_id']}",
                          headers=h)
    assert dl.content == b"specs"
    linked = (await client.get(f"{API}/emails?linked_module=procurement&linked_record_id={PO_ID}", headers=h)).json()
    assert linked["total"] == 1


async def test_send_validation_and_failure_logging(client, env, tenant):
    h = tenant["headers"]
    bad = await client.post(f"{API}/emails/send", headers=h, data={"to": "not-an-email", "subject": "x"})
    assert bad.status_code == 400
    inj = await client.post(f"{API}/emails/send", headers=h, data={"to": "a@acme.com", "subject": "hi\r\nBcc: x@evil.com"})
    assert inj.status_code == 400
    exe = await client.post(f"{API}/emails/send", headers=h, data={"to": "a@acme.com", "subject": "x"},
                            files=[("attachments", ("run.exe", b"MZ", "application/octet-stream"))])
    assert exe.status_code == 400
    env.transport.fail = True
    try:
        failed = await client.post(f"{API}/emails/send", headers=h, data={"to": "a@acme.com", "subject": "down"})
        assert failed.status_code == 502
    finally:
        env.transport.fail = False
    logged = (await client.get(f"{API}/emails?q=down", headers=h)).json()["items"][0]
    assert logged["status"] == "failed" and "smtp down" in logged["error"]


async def test_inbox_sync_dedupes_and_inherits_links(client, env, tenant):
    """TC-FUNC-06: inbound replies are stored and linked to the record of the outbound thread."""
    h, tid = tenant["headers"], tenant["tenant_id"]
    sent = (await client.post(f"{API}/emails/send", headers=h, data={
        "to": "sales@cdw.com", "subject": "Quote", "linked_module": "procurement", "linked_record_id": PO_ID})).json()
    original = (await client.get(f"{API}/emails/{sent['email_id']}", headers=h)).json()

    reply = EmailMessage()
    reply["From"] = "Sales <sales@cdw.com>"
    reply["To"] = "it-ops@acme.com"
    reply["Subject"] = "Re: Quote"
    reply["Message-ID"] = "<reply-1@cdw.com>"
    reply["In-Reply-To"] = original["message_id"]
    reply.set_content("Attached is the quote.")
    reply.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename="quote.pdf")
    unrelated = EmailMessage()
    unrelated["From"] = "news@vendor.com"
    unrelated["To"] = "it-ops@acme.com"
    unrelated["Subject"] = "Newsletter"
    unrelated["Message-ID"] = "<news-1@vendor.com>"
    unrelated.set_content("hello")
    env.reader.messages = [bytes(reply), bytes(unrelated), bytes(reply)]

    result = (await client.post(f"{API}/emails/sync-inbox", headers=h)).json()
    assert result["fetched"] == 3 and result["stored"] == 2 and result["duplicates"] == 1
    inbound = (await client.get(f"{API}/emails?direction=inbound", headers=h)).json()["items"]
    by_subject = {e["subject"]: e for e in inbound}
    assert by_subject["Re: Quote"]["linked_record_id"] == PO_ID
    assert by_subject["Re: Quote"]["attachments"][0]["original_name"] == "quote.pdf"
    assert by_subject["Newsletter"]["linked_module"] is None

    linked = await client.patch(f"{API}/emails/{by_subject['Newsletter']['email_id']}/link", headers=h,
                                json={"linked_module": "license", "linked_record_id": str(uuid.uuid4())})
    assert linked.status_code == 200 and linked.json()["linked_module"] == "license"
    half = await client.patch(f"{API}/emails/{by_subject['Newsletter']['email_id']}/link", headers=h,
                              json={"linked_module": "license"})
    assert half.status_code == 400


async def test_task_assignment_consumer_is_idempotent(env, tenant):
    tid = tenant["tenant_id"]
    user, task = uuid.uuid4(), uuid.uuid4()
    env.directory.users[user] = "j.doe@acme.com"
    consumer = EventConsumer(env.redis, group=f"g-{uuid.uuid4().hex[:6]}", consumer_name="t")
    register(consumer, env.app.state.container.task_notifier, env.redis)
    publisher = EventPublisher(env.redis, "operations-service")
    before = len(env.transport.sent)
    event_id = await publisher.publish("task.assigned", str(tid), {
        "task_id": str(task), "assigned_to": str(user), "title": "Renew SSL", "priority": "high"})
    await consumer.poll_once(block_ms=10)
    assert len(env.transport.sent) == before + 1
    _, msg = env.transport.sent[-1]
    assert msg["To"] == "j.doe@acme.com" and "Renew SSL" in msg["Subject"]
    # redelivery of the same event does not send twice
    handler = next(iter(consumer.handlers.values()))
    await handler(Event(event_type="task.assigned", tenant_id=str(tid), source="x", event_id=event_id,
                        payload={"task_id": str(task), "assigned_to": str(user), "title": "Renew SSL"}))
    assert len(env.transport.sent) == before + 1


async def test_expiration_alert_worker_with_dedup(client, env, tenant):
    """TC-FUNC-07: 15-day SSL expiry -> HTML digest via tenant SMTP; 24h Redis lock blocks duplicates."""
    tid = tenant["tenant_id"]
    env.directory.tenants = [tid]
    env.inventory.items[tid] = [expiring_item(15)]
    worker = env.app.state.container.alert_worker()
    before = len(env.transport.sent)
    assert (await worker.run_once())["digests_sent"] == 1
    _, msg = env.transport.sent[-1]
    assert "1 IT items expire within 30 days" in msg["Subject"]
    assert msg.get_body(preferencelist=("html",)).get_content().count("<tr>") == 2
    assert int(await env.redis.get(f"tenant:{tid}:counts:expiring_30d")) == 1
    assert await env.redis.ttl(f"tenant:{tid}:alerts:daily_expiry_sent") > 86000
    assert (await worker.run_once())["digests_sent"] == 0
    assert len(env.transport.sent) == before + 1
    alerts = (await client.get(f"{API}/emails?q=expire", headers=tenant["headers"])).json()
    assert alerts["total"] == 1 and alerts["items"][0]["category"] == "expiry_alert"

    # SMTP failure releases the lock for the next run
    await env.redis.delete(f"tenant:{tid}:alerts:daily_expiry_sent")
    env.transport.fail = True
    try:
        assert (await worker.run_once())["digests_sent"] == 0
    finally:
        env.transport.fail = False
    assert await env.redis.get(f"tenant:{tid}:alerts:daily_expiry_sent") is None
    run = await client.post(f"{API}/alerts/run", headers=tenant["headers"])
    assert run.json()["digests_sent"] == 1


async def test_rbac_and_isolation(client, env, tenant):
    h = tenant["headers"]
    sent = (await client.post(f"{API}/emails/send", headers=h, data={"to": "a@acme.com", "subject": "iso"})).json()
    reader = await headers_with(env, tenant["tenant_id"], ["email:read"])
    assert (await client.post(f"{API}/emails/send", headers=reader, data={"to": "a@acme.com", "subject": "x"})).status_code == 403
    other = await headers_with(env, uuid.uuid4(), ["email:read"])
    assert (await client.get(f"{API}/emails/{sent['email_id']}", headers=other)).status_code == 404
