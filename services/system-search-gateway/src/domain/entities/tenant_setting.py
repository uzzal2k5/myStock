from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ..value_objects.setting_rules import MASK


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class TenantSetting:
    tenant_id: uuid.UUID
    category: str
    config_key: str
    config_value: str  # ciphertext when is_secret
    is_secret: bool = False
    updated_by: uuid.UUID | None = None
    setting_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    @property
    def display_value(self) -> str:
        return MASK if self.is_secret else self.config_value


@dataclass(frozen=True)
class SearchDocument:
    tenant_id: uuid.UUID
    module: str
    record_id: str
    title: str
    highlight: str = ""
    text: str = ""


@dataclass(frozen=True)
class SearchHit:
    module: str
    record_id: str
    title: str
    highlight: str
    score: float = 0.0
