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
    admin_categories: list[str] = []


class CategoryUpdate(BaseModel):
    """Save a settings form. Empty secret values keep the stored secret; other empty values remove the key."""

    model_config = ConfigDict(extra="forbid")
    values: dict[str, str] = Field(default_factory=dict, max_length=100)
    remove: list[str] = Field(default_factory=list, max_length=100)


class MySmtpUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    host: str | None = Field(default=None, max_length=253)
    port: str | None = Field(default=None, max_length=5)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, max_length=1024)
    security: str | None = Field(default=None, max_length=10)
    from_address: str | None = Field(default=None, max_length=254)
    from_name: str | None = Field(default=None, max_length=100)


class MySmtpResponse(BaseModel):
    allowed: bool  # the Tenant Administrator enabled personal SMTP (smtp.allow_user_override)
    configured: bool
    values: dict[str, str]  # secrets masked


class ConfigAuditEntryResponse(BaseModel):
    audit_id: uuid.UUID
    action: str
    category: str
    changes: dict
    actor_id: uuid.UUID | None
    actor_email: str | None
    source_ip: str | None = None
    user_agent: str | None = None
    correlation_id: str | None = None
    created_at: datetime


class ConfigAuditPage(BaseModel):
    items: list[ConfigAuditEntryResponse]
    total: int
    page: int
    limit: int
    pages: int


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


class InternalSigninSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    values: dict[str, str] = Field(default_factory=dict, max_length=100)
    remove: list[str] = Field(default_factory=list, max_length=100)
    actor_id: uuid.UUID
    actor_email: str | None = Field(default=None, max_length=255)


class IntegrationValues(BaseModel):
    """A meeting client form. Blank (or masked) secrets keep the stored value; other blank values clear it."""

    model_config = ConfigDict(extra="forbid")
    values: dict[str, str] = Field(default_factory=dict, max_length=30)


class IntegrationTestStep(BaseModel):
    ok: bool
    message: str


class IntegrationTestResult(BaseModel):
    ok: bool
    summary: str
    steps: list[IntegrationTestStep]


class IntegrationStatusResponse(BaseModel):
    key: str
    title: str
    summary: str
    enabled: bool
    configured: bool
    values: dict[str, str]  # secrets masked


class IntegrationsResponse(BaseModel):
    # The tenant's enabled sign-in method: users are matched to meeting accounts by its identities.
    directory_method: str | None
    items: list[IntegrationStatusResponse]


class IntegrationSaveResponse(BaseModel):
    integration: IntegrationStatusResponse
    test: IntegrationTestResult | None = None
