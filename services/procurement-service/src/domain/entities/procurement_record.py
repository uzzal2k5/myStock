from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from ..value_objects.procurement_status import (
    ASSET_CATEGORIES,
    OPEN_STATUSES,
    TRANSITIONS,
    ProcurementStatus,
    RecordType,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ProcurementRuleViolation(ValueError):
    pass


@dataclass
class LineItem:
    item_category: str
    quantity: int
    unit_price: Decimal
    manufacturer: str | None = None
    model: str | None = None
    description: str | None = None

    @property
    def subtotal(self) -> Decimal:
        return (self.unit_price * self.quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @property
    def is_asset(self) -> bool:
        return self.item_category in ASSET_CATEGORIES

    def as_dict(self) -> dict[str, Any]:
        return {"item_category": self.item_category, "manufacturer": self.manufacturer, "model": self.model,
                "description": self.description, "quantity": self.quantity, "unit_price": str(self.unit_price)}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "LineItem":
        return cls(item_category=d["item_category"], quantity=int(d["quantity"]),
                   unit_price=Decimal(str(d["unit_price"])), manufacturer=d.get("manufacturer"),
                   model=d.get("model"), description=d.get("description"))


@dataclass
class ProcurementRecord:
    tenant_id: uuid.UUID
    record_type: str
    reference_number: str
    vendor_name: str
    created_by: uuid.UUID
    line_items: list[LineItem] = field(default_factory=list)
    currency: str = "USD"
    status: str = ProcurementStatus.DRAFT.value
    notes: str | None = None
    quote_files: list[dict[str, Any]] = field(default_factory=list)
    status_history: list[dict[str, Any]] = field(default_factory=list)
    converted_at: datetime | None = None
    converted_asset_ids: list[str] = field(default_factory=list)
    pr_po_id: uuid.UUID = field(default_factory=uuid.uuid4)
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    def __post_init__(self) -> None:
        RecordType(self.record_type)
        ProcurementStatus(self.status)
        if not self.line_items:
            raise ProcurementRuleViolation("At least one line item is required")

    @property
    def total_amount(self) -> Decimal:
        return sum((li.subtotal for li in self.line_items), Decimal("0.00"))

    @property
    def is_open(self) -> bool:
        return ProcurementStatus(self.status) in OPEN_STATUSES

    def edit(self, changes: dict[str, Any]) -> None:
        if self.status != ProcurementStatus.DRAFT:
            raise ProcurementRuleViolation("Only draft records can be edited")
        for key, value in changes.items():
            setattr(self, key, value)
        if not self.line_items:
            raise ProcurementRuleViolation("At least one line item is required")
        self.updated_at = _now()

    def transition(self, new_status: str, actor: uuid.UUID, note: str | None = None) -> None:
        target = ProcurementStatus(new_status)
        allowed = TRANSITIONS[RecordType(self.record_type)].get(ProcurementStatus(self.status), set())
        if target not in allowed:
            raise ProcurementRuleViolation(f"Cannot move {self.record_type} from '{self.status}' to '{target}'")
        self.status_history.append({"from": self.status, "to": target.value, "by": str(actor),
                                    "note": note, "at": _now().isoformat()})
        self.status = target.value
        self.updated_at = _now()

    def attach_quote(self, file_meta: dict[str, Any]) -> None:
        if self.status in (ProcurementStatus.CANCELLED, ProcurementStatus.REJECTED):
            raise ProcurementRuleViolation("Cannot attach quotes to a closed record")
        self.quote_files.append(file_meta)
        self.updated_at = _now()

    def asset_units(self) -> list[LineItem]:
        """One entry per physical unit to provision."""
        units: list[LineItem] = []
        for li in self.line_items:
            if li.is_asset:
                units.extend([li] * li.quantity)
        return units

    def ensure_convertible(self) -> None:
        if self.record_type != RecordType.PO:
            raise ProcurementRuleViolation("Only purchase orders can be converted to assets")
        if self.status != ProcurementStatus.RECEIVED:
            raise ProcurementRuleViolation("PO must be in 'received' status before conversion")
        if self.converted_at is not None:
            raise ProcurementRuleViolation("PO has already been converted to assets")
        if not self.asset_units():
            raise ProcurementRuleViolation("PO has no hardware line items to convert")

    def mark_converted(self, asset_ids: list[str]) -> None:
        self.converted_at = _now()
        self.converted_asset_ids = asset_ids
        self.updated_at = self.converted_at

    def search_document(self) -> dict[str, Any]:
        return {"title": f"{self.reference_number} ({self.record_type})",
                "highlight": f"{self.vendor_name} • {self.status} • {self.currency} {self.total_amount}",
                "text": " ".join([self.reference_number, self.vendor_name] +
                                 [f"{li.manufacturer or ''} {li.model or ''}" for li in self.line_items])}
