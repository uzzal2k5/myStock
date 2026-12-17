"""Request/response DTOs for /api/v1/inventory (API ICD section 3)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, IPvAnyAddress, PlainSerializer, field_validator
from typing_extensions import Annotated

from app.models.asset_enums import (
    BillingCycle,
    HardwareCategory,
    HardwareStatus,
    LicenseItemType,
    RecordType,
    SecurityAgentStatus,
    VmStatus,
)
from app.models.vm_os_catalog import MAX_OS_OPTIONS

Money = Annotated[Decimal, PlainSerializer(lambda v: f"{v:.2f}", return_type=str)]
T = TypeVar("T")


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    limit: int
    pages: int


# ---------------- Virtual machines ----------------
class MountPoint(In):
    path: str = Field(min_length=1, max_length=1024, description="Mount path or drive, e.g. /data or D:\\")
    size_gb: int | None = Field(default=None, ge=0, le=10_000_000)
    filesystem: str | None = Field(default=None, max_length=50, description="e.g. xfs, ext4, NTFS")


class VmSecurityFields(In):
    edr_product: str | None = Field(default=None, max_length=255, description="EDR agent, e.g. CrowdStrike Falcon")
    edr_status: SecurityAgentStatus | None = None
    av_product: str | None = Field(default=None, max_length=255, description="Antivirus, e.g. Microsoft Defender")
    av_status: SecurityAgentStatus | None = None
    siem_platform: str | None = Field(default=None, max_length=255, description="SIEM receiving logs, e.g. Splunk")


class VmCreate(VmSecurityFields):
    hostname: str = Field(min_length=1, max_length=255)
    ip_address: IPvAnyAddress | None = None
    os_name: str | None = Field(default=None, max_length=255)
    vcpu: int | None = Field(default=None, gt=0, le=4096)
    ram_gb: int | None = Field(default=None, ge=0, le=1_000_000)
    storage_gb: int | None = Field(default=None, ge=0)
    host_node: str | None = Field(default=None, max_length=255)
    status: VmStatus = VmStatus.RUNNING
    metadata: dict[str, Any] = Field(default_factory=dict)
    siem_integrated: bool = False
    mount_points: list[MountPoint] = Field(default_factory=list, max_length=100)


class VmUpdate(VmSecurityFields):
    hostname: str | None = Field(default=None, min_length=1, max_length=255)
    ip_address: IPvAnyAddress | None = None
    os_name: str | None = Field(default=None, max_length=255)
    vcpu: int | None = Field(default=None, gt=0, le=4096)
    ram_gb: int | None = Field(default=None, ge=0)
    storage_gb: int | None = Field(default=None, ge=0)
    host_node: str | None = Field(default=None, max_length=255)
    status: VmStatus | None = None
    metadata: dict[str, Any] | None = None
    siem_integrated: bool | None = None
    mount_points: list[MountPoint] | None = Field(default=None, max_length=100)


class VmResponse(Out):
    vm_id: uuid.UUID
    tenant_id: uuid.UUID
    hostname: str
    ip_address: str | None
    os_name: str | None
    vcpu: int | None
    ram_gb: int | None
    storage_gb: int | None
    host_node: str | None
    status: str
    metadata: dict[str, Any]
    edr_product: str | None
    edr_status: str | None
    av_product: str | None
    av_status: str | None
    siem_integrated: bool
    siem_platform: str | None
    mount_points: list[dict[str, Any]]
    created_at: datetime
    updated_at: datetime


class VmOsOptionsUpdate(In):
    items: list[str] = Field(max_length=MAX_OS_OPTIONS,
                             description="Operating systems in display order; an empty list restores the defaults")


class VmOsOptionsResponse(BaseModel):
    items: list[str]
    is_default: bool = Field(description="True while the tenant uses the built-in list")


# ---------------- Hardware & laptops ----------------
class HardwareCreate(In):
    asset_tag: str = Field(min_length=1, max_length=100)
    category: HardwareCategory
    manufacturer: str | None = Field(default=None, max_length=255)
    model: str | None = Field(default=None, max_length=255)
    serial_number: str | None = Field(default=None, max_length=255)
    specs: dict[str, Any] = Field(default_factory=dict)
    location: str | None = Field(default=None, max_length=255)
    assigned_user_id: uuid.UUID | None = None
    purchase_date: date | None = None
    warranty_expiry: date | None = None
    po_id: uuid.UUID | None = None
    status: HardwareStatus = HardwareStatus.IN_STOCK


class HardwareUpdate(In):
    asset_tag: str | None = Field(default=None, min_length=1, max_length=100)
    category: HardwareCategory | None = None
    manufacturer: str | None = Field(default=None, max_length=255)
    model: str | None = Field(default=None, max_length=255)
    serial_number: str | None = Field(default=None, max_length=255)
    specs: dict[str, Any] | None = None
    location: str | None = Field(default=None, max_length=255)
    purchase_date: date | None = None
    warranty_expiry: date | None = None
    status: HardwareStatus | None = None


class HardwareAssignRequest(In):
    assigned_user_id: uuid.UUID | None = Field(description="User to assign to, or null to unassign")
    notes: str | None = Field(default=None, max_length=2000)


class HardwareResponse(Out):
    hardware_id: uuid.UUID
    tenant_id: uuid.UUID
    asset_tag: str
    category: str
    manufacturer: str | None
    model: str | None
    serial_number: str | None
    specs: dict[str, Any]
    location: str | None
    assigned_user_id: uuid.UUID | None
    purchase_date: date | None
    warranty_expiry: date | None
    po_id: uuid.UUID | None
    status: str
    created_at: datetime
    updated_at: datetime


class AssignmentResponse(Out):
    assignment_id: uuid.UUID
    hardware_id: uuid.UUID
    user_id: uuid.UUID | None
    action: str
    performed_by: uuid.UUID
    notes: str | None
    created_at: datetime


# ---------------- Licenses & subscriptions ----------------
class LicenseCreate(In):
    item_type: LicenseItemType
    product_name: str = Field(min_length=1, max_length=255)
    vendor: str | None = Field(default=None, max_length=255)
    license_key: str | None = Field(default=None, max_length=4096, description="Write-only; encrypted at rest")
    total_seats: int = Field(default=0, ge=0)
    used_seats: int = Field(default=0, ge=0)
    billing_cycle: BillingCycle | None = None
    cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    cost_center: str | None = Field(default=None, max_length=100)
    owner_user_id: uuid.UUID | None = None
    expiry_date: date | None = None
    auto_renew: bool = False


class LicenseUpdate(In):
    product_name: str | None = Field(default=None, min_length=1, max_length=255)
    vendor: str | None = Field(default=None, max_length=255)
    license_key: str | None = Field(default=None, max_length=4096)
    total_seats: int | None = Field(default=None, ge=0)
    used_seats: int | None = Field(default=None, ge=0)
    billing_cycle: BillingCycle | None = None
    cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    cost_center: str | None = Field(default=None, max_length=100)
    owner_user_id: uuid.UUID | None = None
    expiry_date: date | None = None
    auto_renew: bool | None = None


class LicenseResponse(Out):
    item_id: uuid.UUID
    tenant_id: uuid.UUID
    item_type: str
    product_name: str
    vendor: str | None
    has_license_key: bool
    total_seats: int
    used_seats: int
    available_seats: int
    billing_cycle: str | None
    cost: Money | None
    currency: str
    cost_center: str | None
    owner_user_id: uuid.UUID | None
    expiry_date: date | None
    auto_renew: bool
    created_at: datetime
    updated_at: datetime


# ---------------- Domains & SSL/TLS certificates ----------------
class DomainCertCreate(In):
    record_type: RecordType
    domain_name: str = Field(min_length=1, max_length=255)
    registrar_or_ca: str | None = Field(default=None, max_length=255)
    issued_date: date | None = None
    expiry_date: date | None = None
    auto_renew: bool = False
    dns_or_cert_details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("domain_name")
    @classmethod
    def _domain(cls, v: str) -> str:
        v = v.lower()
        allowed = set("abcdefghijklmnopqrstuvwxyz0123456789-.*")
        if not set(v) <= allowed or ".." in v:
            raise ValueError("invalid domain name")
        return v


class DomainCertUpdate(In):
    registrar_or_ca: str | None = Field(default=None, max_length=255)
    issued_date: date | None = None
    expiry_date: date | None = None
    auto_renew: bool | None = None
    dns_or_cert_details: dict[str, Any] | None = None


class DomainCertResponse(Out):
    record_id: uuid.UUID
    tenant_id: uuid.UUID
    record_type: str
    domain_name: str
    registrar_or_ca: str | None
    issued_date: date | None
    expiry_date: date | None
    auto_renew: bool
    dns_or_cert_details: dict[str, Any]
    created_at: datetime
    updated_at: datetime


# ---------------- Expiring / internal ----------------
class ExpiringItemResponse(Out):
    module: str
    record_id: uuid.UUID
    title: str
    kind: str
    expiry_date: date
    days_remaining: int


class ExpiringResponse(BaseModel):
    days: int
    total: int
    items: list[ExpiringItemResponse]


class BulkHardwareItem(In):
    asset_tag: str = Field(min_length=1, max_length=100)
    category: HardwareCategory
    manufacturer: str | None = None
    model: str | None = None
    serial_number: str | None = None
    specs: dict[str, Any] = Field(default_factory=dict)
    purchase_date: date | None = None


class BulkHardwareRequest(In):
    po_id: uuid.UUID
    items: list[BulkHardwareItem] = Field(min_length=1, max_length=1000)


class BulkHardwareResponse(BaseModel):
    po_id: uuid.UUID
    created_assets_count: int
    hardware_ids: list[uuid.UUID]


class VmAnalytics(BaseModel):
    total: int
    by_status: dict[str, int]
    vcpu: int
    ram_gb: int
    storage_gb: int


class HardwareAnalytics(BaseModel):
    total: int
    by_status: dict[str, int]
    by_category: dict[str, int]


class LicenseSeatUsage(BaseModel):
    item_id: uuid.UUID
    product_name: str
    vendor: str | None
    item_type: str
    total_seats: int
    used_seats: int
    utilization_pct: float
    expiry_date: date | None


class LicenseAnalytics(BaseModel):
    total: int
    by_type: dict[str, int]
    seats_total: int
    seats_used: int
    utilization_pct: float
    top: list[LicenseSeatUsage]


class DomainAnalytics(BaseModel):
    total: int
    by_type: dict[str, int]


class ExpiryMonth(BaseModel):
    month: str
    license: int
    subscription: int
    domain: int
    ssl_tls: int
    warranty: int


class AssignmentDay(BaseModel):
    day: date
    assign: int
    unassign: int


class AnalyticsResponse(BaseModel):
    generated_at: datetime
    vms: VmAnalytics
    hardware: HardwareAnalytics
    licenses: LicenseAnalytics
    domains: DomainAnalytics
    expiry_timeline: list[ExpiryMonth]
    expiring_next_30_days: int
    assignment_activity: list[AssignmentDay]
