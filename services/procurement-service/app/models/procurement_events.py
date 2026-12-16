from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class PurchaseOrderConverted:
    tenant_id: uuid.UUID
    po_id: uuid.UUID
    created_assets_count: int
