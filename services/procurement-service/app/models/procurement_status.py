"""PR/PO lifecycle: statuses, allowed transitions and the permission each transition needs."""

from enum import StrEnum


class PrStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class PoStatus(StrEnum):
    DRAFT = "draft"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    PO_ISSUED = "po_issued"
    PARTIALLY_DELIVERED = "partially_delivered"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class ItemStatus(StrEnum):
    PENDING = "pending"
    ORDERED = "ordered"
    PARTIALLY_DELIVERED = "partially_delivered"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


# (from, to) -> procurement permission action needed. Anything not listed is refused.
#   write   : requester / buyer actions (submit, withdraw, cancel early, issue, record deliveries)
#   review  : pick a PR up for review, send a PO back to draft
#   approve : approve / reject, and cancel anything that was already approved
PR_TRANSITIONS: dict[tuple[PrStatus, PrStatus], str] = {
    (PrStatus.DRAFT, PrStatus.SUBMITTED): "write",
    (PrStatus.DRAFT, PrStatus.CANCELLED): "write",
    (PrStatus.SUBMITTED, PrStatus.DRAFT): "write",          # withdraw for changes
    (PrStatus.SUBMITTED, PrStatus.UNDER_REVIEW): "review",
    (PrStatus.SUBMITTED, PrStatus.CANCELLED): "write",
    (PrStatus.UNDER_REVIEW, PrStatus.APPROVED): "approve",
    (PrStatus.UNDER_REVIEW, PrStatus.REJECTED): "approve",
    (PrStatus.UNDER_REVIEW, PrStatus.DRAFT): "review",      # send back to the requester
    (PrStatus.UNDER_REVIEW, PrStatus.CANCELLED): "approve",
    (PrStatus.REJECTED, PrStatus.DRAFT): "write",           # rework and resubmit
    (PrStatus.APPROVED, PrStatus.CANCELLED): "approve",     # only while it has no open PO
}

PO_TRANSITIONS: dict[tuple[PoStatus, PoStatus], str] = {
    (PoStatus.DRAFT, PoStatus.UNDER_REVIEW): "write",
    (PoStatus.DRAFT, PoStatus.CANCELLED): "write",
    (PoStatus.UNDER_REVIEW, PoStatus.DRAFT): "review",
    (PoStatus.UNDER_REVIEW, PoStatus.APPROVED): "approve",
    (PoStatus.UNDER_REVIEW, PoStatus.CANCELLED): "approve",
    (PoStatus.APPROVED, PoStatus.PO_ISSUED): "write",
    (PoStatus.APPROVED, PoStatus.CANCELLED): "approve",
    (PoStatus.PO_ISSUED, PoStatus.PARTIALLY_DELIVERED): "write",
    (PoStatus.PO_ISSUED, PoStatus.COMPLETED): "write",
    (PoStatus.PO_ISSUED, PoStatus.CANCELLED): "approve",
    (PoStatus.PARTIALLY_DELIVERED, PoStatus.COMPLETED): "write",
    (PoStatus.CANCELLED, PoStatus.DRAFT): "approve",        # reopen (one PO per PR)
}

ITEM_TRANSITIONS: dict[ItemStatus, set[ItemStatus]] = {
    ItemStatus.PENDING: {ItemStatus.ORDERED, ItemStatus.CANCELLED},
    ItemStatus.ORDERED: {ItemStatus.PARTIALLY_DELIVERED, ItemStatus.DELIVERED, ItemStatus.CANCELLED,
                         ItemStatus.PENDING},
    ItemStatus.PARTIALLY_DELIVERED: {ItemStatus.DELIVERED},
    ItemStatus.DELIVERED: set(),
    ItemStatus.CANCELLED: {ItemStatus.PENDING},
}

# Header and item contents can change only before a decision is made on the PR.
PR_EDITABLE = {PrStatus.DRAFT, PrStatus.SUBMITTED, PrStatus.UNDER_REVIEW}
PR_CLOSED = {PrStatus.REJECTED, PrStatus.CANCELLED}
PO_EDITABLE = {PoStatus.DRAFT, PoStatus.UNDER_REVIEW}
PO_CLOSED = {PoStatus.COMPLETED, PoStatus.CANCELLED}
PO_ACTIVE = set(PoStatus) - {PoStatus.CANCELLED}

# Open = still needs work (dashboard counters).
PR_OPEN = {PrStatus.DRAFT, PrStatus.SUBMITTED, PrStatus.UNDER_REVIEW}
PO_OPEN = {PoStatus.DRAFT, PoStatus.UNDER_REVIEW, PoStatus.APPROVED, PoStatus.PO_ISSUED,
           PoStatus.PARTIALLY_DELIVERED}


class OverallStatus(StrEnum):
    """One end-to-end stage per PR/PO, derived from both statuses (never stored, so never stale)."""
    PR_DRAFT = "pr_draft"
    PR_PENDING_APPROVAL = "pr_pending_approval"
    AWAITING_PO = "awaiting_po"
    PO_DRAFT = "po_draft"
    PO_PENDING_APPROVAL = "po_pending_approval"
    READY_TO_ISSUE = "ready_to_issue"
    ORDERED = "ordered"
    PARTIALLY_DELIVERED = "partially_delivered"
    COMPLETED = "completed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


def overall_status(pr_status: str, po_status: str | None) -> OverallStatus:
    pr = PrStatus(pr_status)
    if pr == PrStatus.REJECTED:
        return OverallStatus.REJECTED
    if pr == PrStatus.CANCELLED:
        return OverallStatus.CANCELLED
    if pr == PrStatus.DRAFT:
        return OverallStatus.PR_DRAFT
    if pr in (PrStatus.SUBMITTED, PrStatus.UNDER_REVIEW):
        return OverallStatus.PR_PENDING_APPROVAL
    if po_status is None:
        return OverallStatus.AWAITING_PO
    return {
        PoStatus.CANCELLED: OverallStatus.CANCELLED,
        PoStatus.DRAFT: OverallStatus.PO_DRAFT,
        PoStatus.UNDER_REVIEW: OverallStatus.PO_PENDING_APPROVAL,
        PoStatus.APPROVED: OverallStatus.READY_TO_ISSUE,
        PoStatus.PO_ISSUED: OverallStatus.ORDERED,
        PoStatus.PARTIALLY_DELIVERED: OverallStatus.PARTIALLY_DELIVERED,
        PoStatus.COMPLETED: OverallStatus.COMPLETED,
    }[PoStatus(po_status)]


# Item categories that become hardware assets when a delivered PO is converted (mirrors inventory).
ASSET_CATEGORIES = {"laptop", "desktop", "server", "switch", "router", "firewall", "storage", "peripheral",
                    "mobile", "other"}
ITEM_CATEGORIES = sorted(ASSET_CATEGORIES | {"software", "service"})
