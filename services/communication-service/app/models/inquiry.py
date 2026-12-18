"""An inquiry sent to PipaOps (the developer of myStock) from the in-app Contact page."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum


class InquiryService(StrEnum):
    INFRASTRUCTURE = "infrastructure"
    DEVOPS = "devops"
    CLOUD = "cloud"
    ENTERPRISE_SOFTWARE = "enterprise_software"
    SECURITY = "security"
    SAAS = "saas"
    OTHER = "other"


SERVICE_LABELS = {
    InquiryService.INFRASTRUCTURE: "IT Infrastructure Management",
    InquiryService.DEVOPS: "DevOps & Automation",
    InquiryService.CLOUD: "Cloud & Data Center Solutions",
    InquiryService.ENTERPRISE_SOFTWARE: "Enterprise Software Solutions",
    InquiryService.SECURITY: "Security & Compliance",
    InquiryService.SAAS: "Software as a Service (SaaS)",
    InquiryService.OTHER: "Other",
}


class InquiryStatus(StrEnum):
    RECEIVED = "received"  # stored; no inquiry mailbox configured
    EMAILED = "emailed"  # stored and mailed to the inquiry mailbox
    EMAIL_FAILED = "email_failed"  # stored; mailing it failed (error kept)


@dataclass
class VendorInquiry:
    tenant_id: uuid.UUID
    user_id: uuid.UUID | None
    full_name: str
    organization: str
    email: str
    service: str
    subject: str
    message: str
    mobile: str | None = None
    status: str = InquiryStatus.RECEIVED.value
    email_error: str | None = None
    inquiry_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def service_label(self) -> str:
        return SERVICE_LABELS[InquiryService(self.service)]
