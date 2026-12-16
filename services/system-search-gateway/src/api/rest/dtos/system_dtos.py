"""DTOs for /api/v1/system (API ICD section 7)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class SettingUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config_value: str = Field(min_length=1, max_length=10_000)
    is_secret: bool = False


class SettingResponse(BaseModel):
    setting_id: uuid.UUID
    tenant_id: uuid.UUID
    category: str
    config_key: str
    config_value: str
    is_secret: bool
    updated_at: datetime
    cache_invalidated: bool = False


class SettingsList(BaseModel):
    items: list[SettingResponse]
    total: int
    known_categories: dict[str, str]


class SearchResult(BaseModel):
    module: str
    record_id: str
    title: str
    highlight: str


class SearchResponse(BaseModel):
    query: str
    took_ms: int
    total_hits: int
    results: list[SearchResult]


class InternalSettings(BaseModel):
    settings: dict[str, dict]
