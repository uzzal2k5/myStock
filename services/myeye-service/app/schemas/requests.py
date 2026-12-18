"""Request bodies (responses are plain JSON documents described in the API reference)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

Severity = Literal["critical", "warning", "info"]


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class OperatorCreate(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9._-]{3,64}$")
    display_name: str = Field(min_length=1, max_length=128)
    email: EmailStr | None = None
    role: Literal["viewer", "operator", "admin"]
    password: str = Field(min_length=12, max_length=256)


class OperatorUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    email: EmailStr | None = None
    role: Literal["viewer", "operator", "admin"] | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=256)
    unlock: bool | None = None


class IncidentCreate(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    severity: Severity = "warning"
    component: str | None = Field(default=None, max_length=64)
    summary: str | None = Field(default=None, max_length=5000)


class IncidentAction(BaseModel):
    action: Literal["acknowledge", "resolve", "reopen", "note"]
    note: str | None = Field(default=None, max_length=5000)

    @field_validator("note")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return v.strip() or None if v else None


class ServiceActionRequest(BaseModel):
    action: Literal["restart", "redeploy", "scale"]
    reason: str = Field(min_length=10, max_length=2000)
    replicas: int | None = Field(default=None, ge=0, le=100)
    confirm: Literal[True]  # the console asks the operator to confirm; API callers must say so too


class ThresholdUpdate(BaseModel):
    value: float


class MaintenanceCreate(BaseModel):
    component: str | None = Field(default=None, max_length=64)
    starts_at: datetime
    ends_at: datetime
    reason: str = Field(min_length=5, max_length=2000)


class SilenceCreate(BaseModel):
    alertname: str | None = Field(default=None, max_length=200)
    component: str | None = Field(default=None, max_length=64)
    hours: float = Field(gt=0, le=168)
    comment: str = Field(min_length=5, max_length=1000)


class ChannelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["email", "webhook", "slack", "teams"]
    target: str = Field(min_length=3, max_length=2000)
    min_severity: Severity = "warning"
    enabled: bool = True


class ChannelUpdate(BaseModel):
    target: str | None = Field(default=None, min_length=3, max_length=2000)
    min_severity: Severity | None = None
    enabled: bool | None = None
