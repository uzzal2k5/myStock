"""PR/PO domain model.

A ``Requisition`` (PR) is the aggregate root. It owns its items and at most one ``PurchaseOrder``.
There is no way to build a purchase order without a requisition, and every rule (dates, statuses,
what can still be edited) is checked here before anything reaches the database, which enforces the
structural ones again (foreign keys, unique numbers, the PO/PR date CHECK).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.models.procurement_status import (
    ASSET_CATEGORIES,
    ITEM_TRANSITIONS,
    PO_ACTIVE,
    PO_CLOSED,
    PO_EDITABLE,
    PO_TRANSITIONS,
    PR_CLOSED,
    PR_EDITABLE,
    PR_TRANSITIONS,
    ItemStatus,
    OverallStatus,
    PoStatus,
    PrStatus,
    overall_status,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ProcurementRuleViolation(ValueError):
    """A business rule refused the change (HTTP 409/400 at the edge)."""


def _diff(obj: Any, changes: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Apply ``changes`` to ``obj`` and return {field: {from, to}} for the ones that really changed."""
    out: dict[str, dict[str, Any]] = {}
    for key, value in changes.items():
        old = getattr(obj, key)
        if old != value:
            out[key] = {"from": _plain(old), "to": _plain(value)}
            setattr(obj, key, value)
    return out


def _plain(v: Any) -> Any:
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, (Decimal, uuid.UUID)):
        return str(v)
    return v


@dataclass
class Person:
    user_id: uuid.UUID | None
    name: str | None


@dataclass
class Item:
    tenant_id: uuid.UUID
    pr_id: uuid.UUID
    line_no: int
    description: str
    quantity: int
    item_category: str = "other"
    specifications: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    unit: str | None = None
    unit_price: Decimal | None = None
    currency: str | None = None
    quantity_received: int = 0
    status: str = ItemStatus.PENDING.value
    remarks: str | None = None
    item_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    @property
    def line_total(self) -> Decimal | None:
        if self.unit_price is None:
            return None
        return (self.unit_price * self.quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @property
    def is_asset(self) -> bool:
        return self.item_category in ASSET_CATEGORIES and self.status != ItemStatus.CANCELLED


@dataclass
class PurchaseOrder:
    tenant_id: uuid.UUID
    pr_id: uuid.UUID
    po_number: str
    po_date: date
    vendor_name: str
    created_by: uuid.UUID
    status: str = PoStatus.DRAFT.value
    price: Decimal | None = None
    currency: str | None = None
    remarks: str | None = None
    raised_by_id: uuid.UUID | None = None
    raised_by_name: str | None = None
    converted_at: datetime | None = None
    converted_asset_ids: list[str] = field(default_factory=list)
    po_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)


@dataclass
class Requisition:
    tenant_id: uuid.UUID
    pr_number: str
    subject: str
    pr_date: date
    created_by: uuid.UUID
    status: str = PrStatus.DRAFT.value
    vendor_name: str | None = None
    price: Decimal | None = None
    currency: str | None = None
    remarks: str | None = None
    raised_by_id: uuid.UUID | None = None
    raised_by_name: str | None = None
    quote_files: list[dict[str, Any]] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    po: PurchaseOrder | None = None
    pr_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    # ---- derived -------------------------------------------------------------------------------
    @property
    def overall_status(self) -> OverallStatus:
        return overall_status(self.status, self.po.status if self.po else None)

    @property
    def vendor(self) -> str | None:
        """The PO's vendor once a PO exists, else the vendor proposed on the PR."""
        return self.po.vendor_name if self.po else self.vendor_name

    @property
    def is_closed(self) -> bool:
        return PrStatus(self.status) in PR_CLOSED or (self.po is not None and PoStatus(self.po.status) in PO_CLOSED)

    @property
    def items_total(self) -> Decimal | None:
        totals = [i.line_total for i in self.items if i.status != ItemStatus.CANCELLED]
        if not totals or any(t is None for t in totals):
            return None
        return sum(totals, Decimal("0.00"))

    # ---- PR ------------------------------------------------------------------------------------
    def _touch(self) -> None:
        self.updated_at = _now()

    def edit(self, changes: dict[str, Any]) -> dict[str, dict[str, Any]]:
        core = {"pr_number", "subject", "pr_date", "raised_by_id", "raised_by_name"}
        if core & changes.keys() and PrStatus(self.status) not in PR_EDITABLE:
            raise ProcurementRuleViolation(
                "PR number, subject, date and raised by are locked once the PR is approved, rejected or cancelled")
        if self.is_closed:
            raise ProcurementRuleViolation("This PR/PO is closed and can no longer be changed")
        diff = _diff(self, changes)
        if diff:
            self._touch()
        return diff

    def transition(self, target: str) -> tuple[str, str]:
        """Change the PR status. Returns (from, to). Permission is checked by the caller."""
        frm, to = PrStatus(self.status), PrStatus(target)
        if (frm, to) not in PR_TRANSITIONS:
            raise ProcurementRuleViolation(f"A PR cannot move from '{frm.value}' to '{to.value}'")
        if to == PrStatus.SUBMITTED and not [i for i in self.items if i.status != ItemStatus.CANCELLED]:
            raise ProcurementRuleViolation("Add at least one item before submitting the PR")
        if to == PrStatus.CANCELLED and self.po is not None and PoStatus(self.po.status) != PoStatus.CANCELLED:
            raise ProcurementRuleViolation("Cancel the purchase order first: this PR has an active PO")
        self.status = to.value
        if to in (PrStatus.CANCELLED, PrStatus.REJECTED):
            for item in self.items:
                if item.status == ItemStatus.PENDING:
                    item.status = ItemStatus.CANCELLED.value
                    item.updated_at = _now()
        if to == PrStatus.DRAFT and frm == PrStatus.REJECTED:
            for item in self.items:
                if item.status == ItemStatus.CANCELLED:
                    item.status = ItemStatus.PENDING.value
                    item.updated_at = _now()
        self._touch()
        return frm.value, to.value

    @staticmethod
    def transition_permission(kind: str, frm: str, to: str) -> str | None:
        table = PR_TRANSITIONS if kind == "pr" else PO_TRANSITIONS
        enum = PrStatus if kind == "pr" else PoStatus
        try:
            return table.get((enum(frm), enum(to)))
        except ValueError:
            return None

    # ---- PO ------------------------------------------------------------------------------------
    def raise_po(self, po: PurchaseOrder) -> None:
        if self.po is not None:
            raise ProcurementRuleViolation(f"This PR already has purchase order {self.po.po_number}")
        if self.status != PrStatus.APPROVED:
            raise ProcurementRuleViolation("A purchase order can only be raised for an approved PR")
        if po.po_date < self.pr_date:
            raise ProcurementRuleViolation(
                f"PO date {po.po_date.isoformat()} is earlier than the PR date {self.pr_date.isoformat()}")
        po.pr_id = self.pr_id
        self.po = po
        self._touch()

    def edit_po(self, changes: dict[str, Any]) -> dict[str, dict[str, Any]]:
        po = self._require_po()
        core = {"po_number", "po_date", "vendor_name", "raised_by_id", "raised_by_name"}
        if core & changes.keys() and PoStatus(po.status) not in PO_EDITABLE:
            raise ProcurementRuleViolation(
                "PO number, date, vendor and raised by are locked once the PO is approved")
        if PoStatus(po.status) in PO_CLOSED:
            raise ProcurementRuleViolation("This purchase order is closed and can no longer be changed")
        new_date = changes.get("po_date", po.po_date)
        if new_date < self.pr_date:
            raise ProcurementRuleViolation(
                f"PO date {new_date.isoformat()} is earlier than the PR date {self.pr_date.isoformat()}")
        diff = _diff(po, changes)
        if diff:
            po.updated_at = _now()
            self._touch()
        return diff

    def transition_po(self, target: str) -> tuple[str, str, list[Item]]:
        """Change the PO status; keeps item statuses in step. Returns (from, to, items changed)."""
        po = self._require_po()
        frm, to = PoStatus(po.status), PoStatus(target)
        if (frm, to) not in PO_TRANSITIONS:
            raise ProcurementRuleViolation(f"A PO cannot move from '{frm.value}' to '{to.value}'")
        if to == PoStatus.DRAFT and frm == PoStatus.CANCELLED and self.status != PrStatus.APPROVED:
            raise ProcurementRuleViolation("Only a PO of an approved PR can be reopened")
        if to in (PoStatus.PO_ISSUED, PoStatus.UNDER_REVIEW) and not self.active_items():
            raise ProcurementRuleViolation("The PR has no active items to order")
        if to == PoStatus.CANCELLED and po.converted_at is not None:
            raise ProcurementRuleViolation("Items of this PO were already added to inventory")
        changed: list[Item] = []
        for item in self.items:
            new = _item_status_for_po(item, to)
            if new is not None and new != item.status:
                item.status = new
                if new == ItemStatus.DELIVERED:
                    item.quantity_received = item.quantity
                item.updated_at = _now()
                changed.append(item)
        po.status = to.value
        po.updated_at = _now()
        self._touch()
        return frm.value, to.value, changed

    def _require_po(self) -> PurchaseOrder:
        if self.po is None:
            raise ProcurementRuleViolation("This PR has no purchase order yet")
        return self.po

    # ---- items ---------------------------------------------------------------------------------
    def active_items(self) -> list[Item]:
        return [i for i in self.items if i.status != ItemStatus.CANCELLED]

    def add_item(self, data: dict[str, Any]) -> Item:
        if PrStatus(self.status) not in PR_EDITABLE:
            raise ProcurementRuleViolation("Items can only be added while the PR is in draft, submitted or under review")
        item = Item(tenant_id=self.tenant_id, pr_id=self.pr_id,
                    line_no=max((i.line_no for i in self.items), default=0) + 1, **data)
        if item.currency is None:
            item.currency = self.currency
        self.items.append(item)
        self._touch()
        return item

    def item(self, item_id: uuid.UUID) -> Item:
        for i in self.items:
            if i.item_id == item_id:
                return i
        raise LookupError("Item not found")

    def edit_item(self, item_id: uuid.UUID, changes: dict[str, Any]) -> tuple[Item, dict[str, dict[str, Any]]]:
        item = self.item(item_id)
        core = {"description", "specifications", "quantity", "unit", "item_category", "manufacturer", "model"}
        if core & changes.keys() and PrStatus(self.status) not in PR_EDITABLE:
            raise ProcurementRuleViolation(
                "Item description, specifications and quantity are locked once the PR is approved; "
                "price, status, received quantity and remarks can still be updated")
        if self.is_closed:
            raise ProcurementRuleViolation("This PR/PO is closed and its items can no longer be changed")
        if "status" in changes and changes["status"] != item.status:
            frm, to = ItemStatus(item.status), ItemStatus(changes["status"])
            if to not in ITEM_TRANSITIONS[frm]:
                raise ProcurementRuleViolation(f"An item cannot move from '{frm.value}' to '{to.value}'")
            if to in (ItemStatus.ORDERED, ItemStatus.PARTIALLY_DELIVERED, ItemStatus.DELIVERED) and (
                    self.po is None or PoStatus(self.po.status) not in
                    (PoStatus.PO_ISSUED, PoStatus.PARTIALLY_DELIVERED)):
                raise ProcurementRuleViolation("Items can be marked ordered or delivered once the PO is issued")
        qty = changes.get("quantity", item.quantity)
        received = changes.get("quantity_received", item.quantity_received)
        if received > qty:
            raise ProcurementRuleViolation("Received quantity cannot be more than the ordered quantity")
        if changes.get("status") == ItemStatus.DELIVERED:
            changes["quantity_received"] = qty
        diff = _diff(item, changes)
        if diff:
            item.updated_at = _now()
            self._touch()
        return item, diff

    # ---- quotes / assets -----------------------------------------------------------------------
    def attach_quote(self, file_meta: dict[str, Any]) -> None:
        if self.is_closed:
            raise ProcurementRuleViolation("Cannot attach quotes to a closed PR/PO")
        self.quote_files.append(file_meta)
        self._touch()

    def asset_units(self) -> list[Item]:
        units: list[Item] = []
        for item in self.items:
            if item.is_asset:
                units.extend([item] * (item.quantity_received or item.quantity))
        return units

    def ensure_convertible(self) -> PurchaseOrder:
        po = self._require_po()
        if PoStatus(po.status) not in (PoStatus.PARTIALLY_DELIVERED, PoStatus.COMPLETED):
            raise ProcurementRuleViolation("Items can be added to inventory once the PO is delivered")
        if po.converted_at is not None:
            raise ProcurementRuleViolation("Items of this PO were already added to inventory")
        if not self.asset_units():
            raise ProcurementRuleViolation("The PO has no hardware items to add to inventory")
        return po

    def mark_converted(self, asset_ids: list[str]) -> None:
        po = self._require_po()
        po.converted_at = _now()
        po.converted_asset_ids = asset_ids
        po.updated_at = po.converted_at
        self._touch()

    def search_document(self) -> dict[str, Any]:
        po = f" · {self.po.po_number}" if self.po else ""
        return {"title": f"{self.pr_number}{po} — {self.subject}",
                "highlight": f"{self.vendor or ''} • {self.overall_status.value}",
                "text": " ".join(filter(None, [self.pr_number, self.subject, self.vendor_name, self.remarks,
                                               self.po.po_number if self.po else None,
                                               self.po.vendor_name if self.po else None] +
                                        [i.description for i in self.items]))}


def _item_status_for_po(item: Item, po_status: PoStatus) -> str | None:
    """What an item's status becomes when its PO moves (None = leave it)."""
    current = ItemStatus(item.status)
    if current == ItemStatus.CANCELLED:
        return None
    if po_status == PoStatus.PO_ISSUED and current == ItemStatus.PENDING:
        return ItemStatus.ORDERED.value
    if po_status == PoStatus.COMPLETED:
        return ItemStatus.DELIVERED.value
    if po_status == PoStatus.CANCELLED and current in (ItemStatus.PENDING, ItemStatus.ORDERED):
        return ItemStatus.PENDING.value
    return None


__all__ = ["Item", "Person", "ProcurementRuleViolation", "PurchaseOrder", "Requisition", "PO_ACTIVE"]
