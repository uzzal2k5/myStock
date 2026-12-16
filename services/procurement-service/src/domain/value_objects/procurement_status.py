from enum import StrEnum


class RecordType(StrEnum):
    PR = "PR"
    PO = "PO"


class ProcurementStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"
    ORDERED = "ordered"
    RECEIVED = "received"
    CANCELLED = "cancelled"


OPEN_STATUSES = {ProcurementStatus.DRAFT, ProcurementStatus.APPROVED, ProcurementStatus.ORDERED}

# Workflow: draft -> approved -> ordered -> received (POs). PRs end at approved (then a PO is raised).
TRANSITIONS: dict[RecordType, dict[ProcurementStatus, set[ProcurementStatus]]] = {
    RecordType.PO: {
        ProcurementStatus.DRAFT: {ProcurementStatus.APPROVED, ProcurementStatus.REJECTED, ProcurementStatus.CANCELLED},
        ProcurementStatus.APPROVED: {ProcurementStatus.ORDERED, ProcurementStatus.CANCELLED},
        ProcurementStatus.ORDERED: {ProcurementStatus.RECEIVED, ProcurementStatus.CANCELLED},
    },
    RecordType.PR: {
        ProcurementStatus.DRAFT: {ProcurementStatus.APPROVED, ProcurementStatus.REJECTED, ProcurementStatus.CANCELLED},
        ProcurementStatus.APPROVED: {ProcurementStatus.CANCELLED},
    },
}

# Line-item categories that become hardware assets on conversion (mirrors inventory categories).
ASSET_CATEGORIES = {"laptop", "desktop", "server", "switch", "router", "firewall", "storage", "peripheral",
                    "mobile", "other"}
