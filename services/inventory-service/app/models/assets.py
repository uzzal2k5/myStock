"""Inventory aggregates. Pure Python: no ORM, no HTTP."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, ClassVar

from app.models import counter_metric as cm
from app.models.asset_enums import (
    BillingCycle,
    HardwareCategory,
    HardwareStatus,
    LicenseItemType,
    RecordType,
    SecurityAgentStatus,
    VmStatus,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class DomainRuleViolation(ValueError):
    pass


@dataclass
class Asset:
    """Base class: every asset belongs to exactly one tenant."""

    MODULE: ClassVar[str] = ""
    ID_FIELD: ClassVar[str] = ""

    @property
    def id(self) -> uuid.UUID:
        return getattr(self, self.ID_FIELD)

    def counter_metric(self) -> str:  # pragma: no cover - abstract
        raise NotImplementedError

    def search_document(self) -> dict[str, Any]:  # pragma: no cover - abstract
        raise NotImplementedError

    def validate(self) -> None:
        return None

    def apply(self, changes: dict[str, Any]) -> None:
        for key, value in changes.items():
            if key in ("tenant_id", self.ID_FIELD, "created_at"):
                continue
            setattr(self, key, value)
        self.updated_at = _now()
        self.validate()


@dataclass
class VirtualMachine(Asset):
    MODULE: ClassVar[str] = "virtual_machines"
    ID_FIELD: ClassVar[str] = "vm_id"

    tenant_id: uuid.UUID
    hostname: str
    ip_address: str | None = None
    os_name: str | None = None
    vcpu: int | None = None
    ram_gb: int | None = None
    storage_gb: int | None = None
    host_node: str | None = None
    status: str = VmStatus.RUNNING.value
    metadata: dict[str, Any] = field(default_factory=dict)
    # Security posture
    edr_product: str | None = None
    edr_status: str | None = None
    av_product: str | None = None
    av_status: str | None = None
    siem_integrated: bool = False
    siem_platform: str | None = None
    # [{"path": "/data", "size_gb": 500, "filesystem": "xfs"}, ...]
    mount_points: list[dict[str, Any]] = field(default_factory=list)
    vm_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    def validate(self) -> None:
        VmStatus(self.status)
        for agent in (self.edr_status, self.av_status):
            if agent is not None:
                SecurityAgentStatus(agent)
        self.siem_integrated = bool(self.siem_integrated)
        self.mount_points = list(self.mount_points or [])
        paths = [str(m.get("path", "")) for m in self.mount_points]
        if any(not p for p in paths):
            raise DomainRuleViolation("every mount point needs a path")
        duplicates = sorted({p for p in paths if paths.count(p) > 1})
        if duplicates:
            raise DomainRuleViolation(f"duplicate mount point path(s): {', '.join(duplicates)}")

    def counter_metric(self) -> str:
        return cm.VMS

    def search_document(self) -> dict[str, Any]:
        return {
            "title": self.hostname,
            "highlight": " • ".join(x for x in (self.ip_address, self.os_name) if x),
            "text": " ".join(str(x) for x in (self.hostname, self.ip_address, self.os_name, self.host_node,
                                               self.edr_product, self.av_product, self.siem_platform) if x),
        }


@dataclass
class HardwareAsset(Asset):
    MODULE: ClassVar[str] = "hardware_assets"
    ID_FIELD: ClassVar[str] = "hardware_id"

    tenant_id: uuid.UUID
    asset_tag: str
    category: str
    manufacturer: str | None = None
    model: str | None = None
    serial_number: str | None = None
    specs: dict[str, Any] = field(default_factory=dict)
    location: str | None = None
    assigned_user_id: uuid.UUID | None = None
    purchase_date: date | None = None
    warranty_expiry: date | None = None
    po_id: uuid.UUID | None = None
    status: str = HardwareStatus.IN_STOCK.value
    hardware_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    def validate(self) -> None:
        HardwareCategory(self.category)
        HardwareStatus(self.status)
        if self.assigned_user_id and self.status not in (HardwareStatus.ASSIGNED, HardwareStatus.IN_REPAIR):
            self.status = HardwareStatus.ASSIGNED.value
        if self.purchase_date and self.warranty_expiry and self.warranty_expiry < self.purchase_date:
            raise DomainRuleViolation("warranty_expiry cannot be before purchase_date")

    def assign_to(self, user_id: uuid.UUID | None) -> str:
        if self.status in (HardwareStatus.RETIRED, HardwareStatus.DISPOSED):
            raise DomainRuleViolation(f"Cannot assign an asset in status '{self.status}'")
        if user_id is None:
            self.assigned_user_id = None
            self.status = HardwareStatus.IN_STOCK.value
            action = "unassign"
        else:
            self.assigned_user_id = user_id
            self.status = HardwareStatus.ASSIGNED.value
            action = "assign"
        self.updated_at = _now()
        return action

    def counter_metric(self) -> str:
        return cm.LAPTOPS if self.category == HardwareCategory.LAPTOP else cm.HARDWARE

    def search_document(self) -> dict[str, Any]:
        return {
            "title": f"{self.asset_tag} ({self.manufacturer or ''} {self.model or ''})".replace("( ", "(").strip(),
            "highlight": " • ".join(x for x in (self.category, self.serial_number, self.status) if x),
            "text": " ".join(str(x) for x in (self.asset_tag, self.serial_number, self.manufacturer, self.model,
                                               self.category, self.location) if x),
        }


@dataclass
class HardwareAssignment:
    tenant_id: uuid.UUID
    hardware_id: uuid.UUID
    user_id: uuid.UUID | None
    action: str
    performed_by: uuid.UUID
    notes: str | None = None
    assignment_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)


@dataclass
class LicenseSubscription(Asset):
    MODULE: ClassVar[str] = "licenses_subscriptions"
    ID_FIELD: ClassVar[str] = "item_id"

    tenant_id: uuid.UUID
    item_type: str
    product_name: str
    vendor: str | None = None
    license_key_encrypted: str | None = None
    total_seats: int = 0
    used_seats: int = 0
    billing_cycle: str | None = None
    cost: Decimal | None = None
    currency: str = "USD"
    cost_center: str | None = None
    owner_user_id: uuid.UUID | None = None
    expiry_date: date | None = None
    auto_renew: bool = False
    item_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    def validate(self) -> None:
        LicenseItemType(self.item_type)
        if self.billing_cycle:
            BillingCycle(self.billing_cycle)
        if self.total_seats and self.used_seats > self.total_seats:
            raise DomainRuleViolation("used_seats cannot exceed total_seats")

    @property
    def available_seats(self) -> int:
        return max(self.total_seats - self.used_seats, 0)

    def counter_metric(self) -> str:
        return cm.SUBSCRIPTIONS if self.item_type == LicenseItemType.SUBSCRIPTION else cm.LICENSES

    def search_document(self) -> dict[str, Any]:
        return {
            "title": f"{self.product_name} ({self.item_type})",
            "highlight": " • ".join(x for x in (
                f"Expires {self.expiry_date}" if self.expiry_date else None, self.vendor) if x),
            "text": " ".join(str(x) for x in (self.product_name, self.vendor, self.cost_center) if x),
        }


@dataclass
class DomainCertificate(Asset):
    MODULE: ClassVar[str] = "domains_certificates"
    ID_FIELD: ClassVar[str] = "record_id"

    tenant_id: uuid.UUID
    record_type: str
    domain_name: str
    registrar_or_ca: str | None = None
    issued_date: date | None = None
    expiry_date: date | None = None
    auto_renew: bool = False
    dns_or_cert_details: dict[str, Any] = field(default_factory=dict)
    record_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    def validate(self) -> None:
        RecordType(self.record_type)
        if self.issued_date and self.expiry_date and self.expiry_date < self.issued_date:
            raise DomainRuleViolation("expiry_date cannot be before issued_date")

    def counter_metric(self) -> str:
        return cm.SSL_CERTIFICATES if self.record_type == RecordType.SSL_TLS else cm.DOMAINS

    def search_document(self) -> dict[str, Any]:
        label = "SSL/TLS" if self.record_type == RecordType.SSL_TLS else "Domain"
        return {
            "title": f"{self.domain_name} ({label})",
            "highlight": " • ".join(x for x in (
                f"Expires {self.expiry_date}" if self.expiry_date else None, self.registrar_or_ca) if x),
            "text": " ".join(str(x) for x in (self.domain_name, self.registrar_or_ca) if x),
        }


@dataclass(frozen=True)
class ExpiringItem:
    module: str
    record_id: uuid.UUID
    title: str
    expiry_date: date
    days_remaining: int
    kind: str
