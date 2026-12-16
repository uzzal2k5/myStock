import uuid
from decimal import Decimal

import pytest

from src.application.services.upload_policy import display_name, sniff
from src.domain.entities.procurement_record import LineItem, ProcurementRecord, ProcurementRuleViolation


def _po(**kw):
    return ProcurementRecord(tenant_id=uuid.uuid4(), record_type="PO", reference_number="PO-1", vendor_name="V",
                             created_by=uuid.uuid4(), line_items=[
                                 LineItem("laptop", 2, Decimal("2499.00")), LineItem("software", 1, Decimal("10.005"))],
                             **kw)


def test_totals_and_units():
    po = _po()
    assert po.total_amount == Decimal("5008.01")
    assert len(po.asset_units()) == 2


def test_workflow_rules():
    po = _po()
    actor = uuid.uuid4()
    with pytest.raises(ProcurementRuleViolation):
        po.transition("received", actor)
    for s in ("approved", "ordered", "received"):
        po.transition(s, actor)
    po.ensure_convertible()
    po.mark_converted(["a", "b"])
    with pytest.raises(ProcurementRuleViolation):
        po.ensure_convertible()


def test_requires_line_items():
    with pytest.raises(ProcurementRuleViolation):
        ProcurementRecord(tenant_id=uuid.uuid4(), record_type="PO", reference_number="x", vendor_name="v",
                          created_by=uuid.uuid4(), line_items=[])


def test_upload_helpers():
    assert sniff(b"%PDF-1.4 ...")[1] == ".pdf"
    assert display_name("..\\..\\evil<script>.pdf") == "evilscript.pdf"
    assert display_name(None) == "quote"
