from __future__ import annotations

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class SettingsChanged:
    tenant_id: uuid.UUID
    category: str
    config_key: str
