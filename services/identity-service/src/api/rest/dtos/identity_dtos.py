"""Request/response DTOs (Pydantic v2) matching the API ICD section 2."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

Provider = Literal["local", "ad", "ldap", "sso"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TenantCreateRequest(StrictModel):
    name: str = Field(min_length=2, max_length=255)
    subdomain: str = Field(min_length=1, max_length=63, pattern=r"^[a-z0-9-]+$")
    admin_full_name: str = Field(min_length=1, max_length=255)
    admin_email: EmailStr
    admin_password: str = Field(min_length=12, max_length=256)


class TenantResponse(BaseModel):
    tenant_id: uuid.UUID
    name: str
    subdomain: str
    status: str
    admin_user_id: uuid.UUID
    created_at: datetime


class LoginRequest(StrictModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=1024)
    provider: Literal["local", "ad", "ldap"] = "local"


class RefreshRequest(StrictModel):
    refresh_token: str = Field(min_length=10, max_length=128)


class SsoCallbackRequest(StrictModel):
    code: str = Field(min_length=1, max_length=4096)
    state: str = Field(min_length=10, max_length=512)


class LoginUser(BaseModel):
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    role: str | None


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: LoginUser


class UserCreateRequest(StrictModel):
    email: EmailStr
    full_name: str | None = Field(default=None, max_length=255)
    auth_provider: Provider = "local"
    password: str | None = Field(default=None, max_length=256)
    role_id: uuid.UUID | None = None
    is_active: bool = True


class UserUpdateRequest(StrictModel):
    full_name: str | None = Field(default=None, max_length=255)
    is_active: bool | None = None
    role_id: uuid.UUID | None = None
    password: str | None = Field(default=None, max_length=256)


class UserResponse(BaseModel):
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    full_name: str | None
    auth_provider: str
    role_id: uuid.UUID | None
    is_active: bool
    created_at: datetime


class UserPage(BaseModel):
    items: list[UserResponse]
    total: int
    page: int
    limit: int
    pages: int


class RoleCreateRequest(StrictModel):
    name: str = Field(min_length=2, max_length=100, pattern=r"^[A-Za-z0-9_\- ]+$")
    permissions: dict[str, list[str]]


class RoleUpdateRequest(StrictModel):
    name: str | None = Field(default=None, min_length=2, max_length=100, pattern=r"^[A-Za-z0-9_\- ]+$")
    permissions: dict[str, list[str]] | None = None


class RoleResponse(BaseModel):
    role_id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    permissions: dict[str, list[str]]
    is_system: bool = False


class RolePage(BaseModel):
    items: list[RoleResponse]
    total: int
    page: int
    limit: int
    pages: int


class InternalTenant(BaseModel):
    tenant_id: uuid.UUID
    name: str
    subdomain: str


class InternalUser(BaseModel):
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    full_name: str | None
    is_active: bool
