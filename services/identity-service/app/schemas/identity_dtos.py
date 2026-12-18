"""Request/response DTOs (Pydantic v2) matching the API ICD section 2."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, EmailStr, Field

Provider = Literal["local", "ad", "ldap", "sso"]
TenantRoleName = Literal["tenant_admin", "contributor", "tenant_user"]
# Human-readable Tenant ID ("acme-corp"); also accepted wherever a tenant UUID used to be required.
SLUG_PATTERN = r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"
TENANT_REF_PATTERN = r"^[A-Za-z0-9-]{1,63}$|^[0-9a-fA-F-]{36}$"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TenantCreateRequest(StrictModel):
    name: str = Field(min_length=2, max_length=255)
    # The Tenant ID people sign in with. Optional: derived from the name when left out.
    # "subdomain" is still accepted for older clients.
    slug: str | None = Field(default=None, min_length=1, max_length=63, pattern=SLUG_PATTERN,
                             validation_alias=AliasChoices("slug", "subdomain"))
    admin_full_name: str = Field(min_length=1, max_length=255)
    admin_email: EmailStr
    admin_password: str = Field(min_length=12, max_length=256)


class TenantResponse(BaseModel):
    tenant_id: uuid.UUID
    name: str
    slug: str
    status: str
    admin_user_id: uuid.UUID
    created_at: datetime


class LoginRequest(StrictModel):
    # Tenant ID (slug such as "acme-corp"); the X-Tenant-ID header is still accepted instead.
    tenant: str | None = Field(default=None, max_length=63, pattern=TENANT_REF_PATTERN)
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
    tenant: str
    tenant_name: str
    email: str
    role: str | None
    tenant_role: TenantRoleName
    auth_provider: Provider = "local"
    full_name: str | None = None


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
    tenant_role: TenantRoleName = "tenant_user"


class UserUpdateRequest(StrictModel):
    full_name: str | None = Field(default=None, max_length=255)
    is_active: bool | None = None
    role_id: uuid.UUID | None = None
    password: str | None = Field(default=None, max_length=256)
    tenant_role: TenantRoleName | None = None


class UserResponse(BaseModel):
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    full_name: str | None
    auth_provider: str
    role_id: uuid.UUID | None
    tenant_role: TenantRoleName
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
    slug: str


class TenantProfile(BaseModel):
    tenant_id: uuid.UUID
    tenant: str  # human-readable Tenant ID
    name: str
    status: str
    created_at: datetime


class TenantRenameRequest(StrictModel):
    name: str = Field(min_length=2, max_length=255)


class TenantDomainResponse(BaseModel):
    tenant: str
    custom_domain: str | None
    status: Literal["none", "pending", "verified"]
    updated_at: datetime | None = None
    verified_at: datetime | None = None
    # DNS record that proves ownership; shown to Tenant Administrators only.
    txt_name: str | None = None
    txt_value: str | None = None


class TenantDomainRequest(StrictModel):
    domain: str = Field(min_length=1, max_length=255)
    confirm: str = Field(min_length=1, max_length=255, description="The same domain typed again")


class TenantDomainVerifyResponse(BaseModel):
    verified: bool
    message: str
    domain: TenantDomainResponse


class DomainTenantResponse(BaseModel):
    tenant: str  # Tenant ID to pre-fill on the sign-in page


class MyProfileResponse(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str | None
    username: str
    auth_provider: str
    tenant_role: TenantRoleName
    role: str | None
    tenant: str
    tenant_name: str
    created_at: datetime


class AuditEntryResponse(BaseModel):
    audit_id: uuid.UUID
    action: str
    target_type: str
    target_id: str | None
    actor_id: uuid.UUID | None
    actor_email: str | None
    details: dict
    source_ip: str | None = None
    user_agent: str | None = None
    correlation_id: str | None = None
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditEntryResponse]
    total: int
    page: int
    limit: int
    pages: int


class DirectoryEntry(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str | None
    is_active: bool = True


class DirectoryPage(BaseModel):
    """Active colleagues for person pickers (task assignee, credential sharing): no roles or settings."""
    items: list[DirectoryEntry]


class InternalUser(BaseModel):
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    full_name: str | None
    is_active: bool


SignInMethodName = Literal["ad", "ldap", "sso"]


class SignInMethodResponse(BaseModel):
    method: SignInMethodName
    label: str
    enabled: bool
    configured: bool
    values: dict[str, str]  # secrets masked


class SignInStatusResponse(BaseModel):
    active_method: SignInMethodName | None
    methods: list[SignInMethodResponse]


class SignInTestRequest(StrictModel):
    values: dict[str, str] = Field(default_factory=dict, max_length=60)
    test_email: EmailStr | None = None
    test_password: str | None = Field(default=None, max_length=1024)


class SignInSaveRequest(StrictModel):
    values: dict[str, str] = Field(default_factory=dict, max_length=60)
    enabled: bool = False


class TestStepResponse(BaseModel):
    ok: bool
    message: str


class SignInTestResponse(BaseModel):
    ok: bool
    summary: str
    steps: list[TestStepResponse]


class SignInSaveResponse(SignInStatusResponse):
    message: str
    test: SignInTestResponse | None = None


class PublicSignInMethod(BaseModel):
    """What the sign-in page should offer for a Tenant ID (no configuration details)."""

    method: Literal["local", "ad", "ldap", "sso"]
    label: str
    sso_provider: str | None = None
