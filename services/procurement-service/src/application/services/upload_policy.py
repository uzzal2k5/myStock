"""Upload validation for vendor quotes (TC-SEC-06): type sniffing + UUID file names."""

from __future__ import annotations

import uuid

from common_errors import BadRequestError

SIGNATURES = {
    "application/pdf": (b"%PDF-", ".pdf"),
    "image/png": (b"\x89PNG\r\n\x1a\n", ".png"),
    "image/jpeg": (b"\xff\xd8\xff", ".jpg"),
}


def sniff(data: bytes) -> tuple[str, str]:
    for content_type, (magic, ext) in SIGNATURES.items():
        if data.startswith(magic):
            return content_type, ext
    raise BadRequestError("Unsupported file type: upload a PDF, PNG or JPEG quote")


def safe_stored_name(ext: str) -> str:
    """Never derived from the client file name: blocks ../ traversal and script extensions."""
    return f"{uuid.uuid4()}{ext}"


def display_name(original: str | None) -> str:
    name = (original or "quote").replace("\\", "/").split("/")[-1]
    cleaned = "".join(c for c in name if c.isalnum() or c in "._- ")[:200].strip(". ")
    return cleaned or "quote"
