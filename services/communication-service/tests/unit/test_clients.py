import uuid
from email.message import EmailMessage

import httpx
import pytest
from common_errors import UpstreamServiceError

from app.services.clients import mail_clients
from app.services.clients.mail_clients import ImapReader, SmtpTransport
from app.services.clients.service_clients import IdentityDirectoryClient, InventoryExpiryClient


class Config:
    def __init__(self, values):
        self.values = values

    async def require_category(self, tenant_id, category, keys):
        return self.values[category]

    async def get_category(self, tenant_id, category):
        return self.values.get(category, {})


async def test_smtp_transport_uses_tenant_settings(monkeypatch):
    sent = {}

    async def fake_send(message, **kw):
        sent.update(kw)

    monkeypatch.setattr(mail_clients.aiosmtplib, "send", fake_send)
    t = SmtpTransport(Config({"smtp": {"host": "smtp.acme.com", "from_address": "it@acme.com", "security": "ssl",
                                       "username": "u", "password": "p"}}))
    assert await t.sender_address(uuid.uuid4()) == "it@acme.com"
    await t.send(uuid.uuid4(), EmailMessage())
    assert sent["hostname"] == "smtp.acme.com" and sent["port"] == 465 and sent["use_tls"] is True


async def test_personal_smtp_override_only_when_allowed(monkeypatch):
    from dynamic_config import user_smtp_category

    sent = {}

    async def fake_send(message, **kw):
        sent.update(kw)

    monkeypatch.setattr(mail_clients.aiosmtplib, "send", fake_send)
    uid = uuid.uuid4()
    tenant = {"host": "smtp.acme.com", "from_address": "it@acme.com", "from_name": "Acme IT"}
    mine = {"host": "smtp.me.com", "port": "2525", "security": "none", "from_address": "me@acme.com"}
    t = SmtpTransport(Config({"smtp": tenant, user_smtp_category(uid): mine}))
    # not allowed by the tenant: global server, even for the user
    assert await t.sender_address(uuid.uuid4(), uid) == "Acme IT <it@acme.com>"
    await t.send(uuid.uuid4(), EmailMessage(), uid)
    assert sent["hostname"] == "smtp.acme.com"
    # allowed: the user's own server for their mail, global for system mail
    t = SmtpTransport(Config({"smtp": {**tenant, "allow_user_override": "true"}, user_smtp_category(uid): mine}))
    assert await t.sender_address(uuid.uuid4(), uid) == "me@acme.com"
    await t.send(uuid.uuid4(), EmailMessage(), uid)
    assert sent["hostname"] == "smtp.me.com" and sent["port"] == 2525 and sent["start_tls"] is False
    await t.send(uuid.uuid4(), EmailMessage())
    assert sent["hostname"] == "smtp.acme.com"
    # allowed but the user has no server of their own
    assert await t.sender_address(uuid.uuid4(), uuid.uuid4()) == "Acme IT <it@acme.com>"


async def test_imap_reader_fetches_unseen(monkeypatch):
    class FakeImap:
        def __init__(self, host, port, ssl_context=None, timeout=None):
            self.host = host

        def login(self, u, p):
            pass

        def select(self, box):
            pass

        def uid(self, cmd, *args):
            if cmd == "search":
                return "OK", [b"1 2"]
            return "OK", [(b"1 (RFC822)", b"raw-" + args[0])]

        def logout(self):
            pass

    monkeypatch.setattr(mail_clients.imaplib, "IMAP4_SSL", FakeImap)
    r = ImapReader(Config({"imap": {"host": "imap.acme.com", "username": "u", "password": "p"}}))
    assert await r.fetch_unseen(uuid.uuid4(), 10) == [b"raw-1", b"raw-2"]


async def test_service_clients():
    tid, uid = uuid.uuid4(), uuid.uuid4()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-internal-token"] == "tok"
        if request.url.path == "/internal/v1/tenants/active":
            return httpx.Response(200, json=[{"tenant_id": str(tid)}])
        if request.url.path.startswith("/internal/v1/users/"):
            return httpx.Response(200, json={"email": "a@acme.com", "is_active": True})
        return httpx.Response(200, json={"items": [{"title": "x"}]})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    ident = IdentityDirectoryClient("http://identity", "tok", http)
    assert await ident.active_tenant_ids() == [tid]
    assert await ident.user_email(tid, uid) == "a@acme.com"
    inv = InventoryExpiryClient("http://inventory", "tok", http)
    assert await inv.expiring(tid, 30) == [{"title": "x"}]

    down = IdentityDirectoryClient("http://identity", "tok",
                                   httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))))
    with pytest.raises(UpstreamServiceError):
        await down.active_tenant_ids()
    missing = IdentityDirectoryClient("http://identity", "tok",
                                      httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(404))))
    assert await missing.user_email(tid, uid) is None
