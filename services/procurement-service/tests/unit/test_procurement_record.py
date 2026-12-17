import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.procurement_record import ProcurementRuleViolation, PurchaseOrder, Requisition
from app.models.procurement_status import OverallStatus, overall_status

T, U = uuid.uuid4(), uuid.uuid4()


def pr(**kw) -> Requisition:
    r = Requisition(tenant_id=T, pr_number="PR-1", subject="Laptops", pr_date=date(2026, 12, 1), created_by=U, **kw)
    r.add_item({"description": "Laptop", "quantity": 2, "item_category": "laptop", "unit_price": Decimal("10.00")})
    return r


def po(day: int = 2) -> PurchaseOrder:
    return PurchaseOrder(tenant_id=T, pr_id=uuid.uuid4(), po_number="PO-1", po_date=date(2026, 12, day),
                         vendor_name="Dell", created_by=U)


def approve(r: Requisition) -> Requisition:
    for s in ("submitted", "under_review", "approved"):
        r.transition(s)
    return r


def test_po_requires_an_approved_pr_and_a_valid_date():
    r = pr()
    with pytest.raises(ProcurementRuleViolation, match="approved PR"):
        r.raise_po(po())
    approve(r)
    with pytest.raises(ProcurementRuleViolation, match="earlier than the PR date"):
        r.raise_po(PurchaseOrder(tenant_id=T, pr_id=r.pr_id, po_number="PO-0", po_date=date(2026, 11, 30),
                                 vendor_name="X", created_by=U))
    r.raise_po(po())
    assert r.po.pr_id == r.pr_id and r.overall_status == OverallStatus.PO_DRAFT
    with pytest.raises(ProcurementRuleViolation, match="already has"):
        r.raise_po(po())
    with pytest.raises(ProcurementRuleViolation, match="earlier"):
        r.edit_po({"po_date": date(2026, 11, 1)})


def test_status_sync_items_follow_the_po():
    r = approve(pr())
    r.raise_po(po())
    for s in ("under_review", "approved", "po_issued"):
        r.transition_po(s)
    assert r.items[0].status == "ordered" and r.overall_status == OverallStatus.ORDERED
    _, _, changed = r.transition_po("completed")
    assert changed and r.items[0].status == "delivered" and r.items[0].quantity_received == 2
    assert r.asset_units() and len(r.asset_units()) == 2
    with pytest.raises(ProcurementRuleViolation):
        r.transition_po("cancelled")


def test_locks_after_approval_but_price_stays_editable():
    r = approve(pr())
    with pytest.raises(ProcurementRuleViolation, match="locked"):
        r.edit({"subject": "New"})
    assert r.edit({"remarks": "ok", "price": Decimal("5")})["remarks"] == {"from": None, "to": "ok"}
    item = r.items[0]
    with pytest.raises(ProcurementRuleViolation, match="locked"):
        r.edit_item(item.item_id, {"quantity": 9})
    r.edit_item(item.item_id, {"unit_price": Decimal("12.50")})
    assert item.line_total == Decimal("25.00") and r.items_total == Decimal("25.00")
    with pytest.raises(ProcurementRuleViolation, match="once the PO is issued"):
        r.edit_item(item.item_id, {"status": "ordered"})
    with pytest.raises(ProcurementRuleViolation, match="Items can only be added"):
        r.add_item({"description": "x", "quantity": 1})


def test_invalid_transitions_and_rules():
    r = pr()
    with pytest.raises(ProcurementRuleViolation):
        r.transition("approved")
    empty = Requisition(tenant_id=T, pr_number="PR-2", subject="s", pr_date=date(2026, 1, 1), created_by=U)
    with pytest.raises(ProcurementRuleViolation, match="at least one item"):
        empty.transition("submitted")
    with pytest.raises(ProcurementRuleViolation, match="no purchase order"):
        empty.transition_po("approved")
    with pytest.raises(LookupError):
        r.item(uuid.uuid4())
    assert Requisition.transition_permission("pr", "under_review", "approved") == "approve"
    assert Requisition.transition_permission("po", "draft", "under_review") == "write"
    assert Requisition.transition_permission("pr", "bogus", "approved") is None
    r.transition("cancelled")
    assert r.is_closed and r.items[0].status == "cancelled"
    with pytest.raises(ProcurementRuleViolation, match="closed"):
        r.attach_quote({})


@pytest.mark.parametrize("pr_status,po_status,expected", [
    ("draft", None, "pr_draft"), ("submitted", None, "pr_pending_approval"), ("approved", None, "awaiting_po"),
    ("approved", "under_review", "po_pending_approval"), ("approved", "approved", "ready_to_issue"),
    ("approved", "partially_delivered", "partially_delivered"), ("approved", "cancelled", "cancelled"),
    ("rejected", None, "rejected"),
])
def test_overall_status(pr_status, po_status, expected):
    assert overall_status(pr_status, po_status).value == expected
