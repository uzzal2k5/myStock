"""Structured JSON logging with request correlation IDs."""

from __future__ import annotations

import json
import logging
import sys
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone

from starlette.types import ASGIApp, Message, Receive, Scope, Send

correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)
tenant_id_var: ContextVar[str | None] = ContextVar("tenant_id", default=None)
# Where the current request came from, for audit records: the browser's IP (the web frontend sets
# X-Forwarded-For to the address it saw) and its User-Agent.
client_ip_var: ContextVar[str | None] = ContextVar("client_ip", default=None)
user_agent_var: ContextVar[str | None] = ContextVar("user_agent", default=None)

_REDACT_KEYS = {"password", "secret", "token", "authorization", "config_value", "license_key"}
_STD_ATTRS = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload: dict = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "msg": record.getMessage(),
            "correlation_id": correlation_id_var.get(),
            "tenant_id": tenant_id_var.get(),
        }
        for key, value in record.__dict__.items():
            if key in _STD_ATTRS or key.startswith("_"):
                continue
            payload[key] = "***" if key.lower() in _REDACT_KEYS else value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(service: str, level: str = "INFO") -> logging.Logger:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    return logging.getLogger(service)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def request_context() -> dict[str, str | None]:
    """Source of the current request (IP, user agent, correlation ID) for audit entries."""
    return {"source_ip": client_ip_var.get(), "user_agent": user_agent_var.get(),
            "correlation_id": correlation_id_var.get()}


def _client_ip(scope: Scope, headers: dict[bytes, bytes]) -> str | None:
    forwarded = headers.get(b"x-forwarded-for", b"").decode("latin-1").split(",")[0].strip()
    if forwarded:
        return forwarded[:64]
    client = scope.get("client")
    return str(client[0])[:64] if client else None


class CorrelationIdMiddleware:
    """Pure ASGI middleware: reads/creates X-Correlation-ID and echoes it in the response."""

    header = b"x-correlation-id"

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        raw = headers.get(self.header, b"").decode("latin-1")[:64]
        cid = raw if raw and all(c.isalnum() or c in "-_" for c in raw) else str(uuid.uuid4())
        token = correlation_id_var.set(cid)
        tenant = headers.get(b"x-tenant-id", b"").decode("latin-1")[:64] or None
        ttoken = tenant_id_var.set(tenant)
        itoken = client_ip_var.set(_client_ip(scope, headers))
        agent = headers.get(b"user-agent", b"").decode("latin-1")[:512] or None
        atoken = user_agent_var.set(agent)

        async def _send(message: Message) -> None:
            if message["type"] == "http.response.start":
                message.setdefault("headers", [])
                message["headers"].append((self.header, cid.encode()))
            await send(message)

        try:
            await self.app(scope, receive, _send)
        finally:
            correlation_id_var.reset(token)
            tenant_id_var.reset(ttoken)
            client_ip_var.reset(itoken)
            user_agent_var.reset(atoken)


__all__ = [
    "CorrelationIdMiddleware",
    "JsonFormatter",
    "client_ip_var",
    "configure_logging",
    "correlation_id_var",
    "get_logger",
    "request_context",
    "tenant_id_var",
    "user_agent_var",
]
