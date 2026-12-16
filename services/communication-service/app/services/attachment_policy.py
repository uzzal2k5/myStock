"""Attachment naming: stored under a UUID name, never the client-supplied path (TC-SEC-06)."""

from __future__ import annotations

import mimetypes
import uuid

BLOCKED_EXTENSIONS = {".exe", ".bat", ".cmd", ".com", ".js", ".vbs", ".ps1", ".scr", ".msi", ".jar", ".sh"}


def display_name(original: str | None) -> str:
    name = (original or "attachment").replace("\\", "/").split("/")[-1]
    cleaned = "".join(c for c in name if c.isalnum() or c in "._- ")[:200].strip(". ")
    return cleaned or "attachment"


def is_blocked(name: str) -> bool:
    lowered = name.lower()
    return any(lowered.endswith(ext) for ext in BLOCKED_EXTENSIONS)


def stored_name(original: str) -> str:
    ext = mimetypes.guess_extension(mimetypes.guess_type(original)[0] or "") or ".bin"
    return f"{uuid.uuid4()}{ext}"
