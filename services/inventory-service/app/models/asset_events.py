from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class AssetChanged:
    """Emitted after commit; consumed by the search indexer (System & Search Gateway)."""

    tenant_id: uuid.UUID
    module: str
    record_id: uuid.UUID
    action: str  # "upsert" | "delete"
    document: dict[str, Any] = field(default_factory=dict)
