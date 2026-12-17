"""DTOs for /api/v1/procurement: purchase requisitions, their purchase order, items and audit."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator
from typing_extensions import Annotated

from app.models.procurement_status import ItemStatus

Money = Annotated[Decimal, PlainSerializer(lambda v: f"{v:.2f}", return_type=str)]
OptMoney = Annotated[Decimal | None, PlainSerializer(lambda v: None if v is None else f"{v:.2f}",
                                                     return_type=str | None)]
Category = Literal["laptop", "desktop", "server", "switch", "router", "firewall", "storage", "peripheral",
                   "mobile", "other", "software", "service"]
Number = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._/\-]*$")]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Price = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
EARLIEST = date(2000, 1, 1)


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def _blank_is_none(cls, v: Any) -> Any:
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("currency", mode="before", check_fields=False)
    @classmethod
    def _upper(cls, v: Any) -> Any:
        return v.strip().upper() if isinstance(v, str) else v

    @field_validator("pr_date", "po_date", check_fields=False)
    @classmethod
    def _sane_date(cls, v: date | None) -> date | None:
        if v is not None and v < EARLIEST:
            raise ValueError("date must be on or after 2000-01-01")
        return v


# ---- items -------------------------------------------------------------------------------------
class ItemIn(In):
    description: str = Field(min_length=1, max_length=1000)
    quantity: int = Field(gt=0, le=1_000_000)
    item_category: Category = "other"
    specifications: str | None = Field(default=None, max_length=4000)
    manufacturer: str | None = Field(default=None, max_length=255)
    model: str | None = Field(default=None, max_length=255)
    unit: str | None = Field(default=None, max_length=30)
    unit_price: Price | None = None
    currency: Currency | None = None
    remarks: str | None = Field(default=None, max_length=2000)


class ItemUpdate(In):
    description: str | None = Field(default=None, min_length=1, max_length=1000)
    quantity: int | None = Field(default=None, gt=0, le=1_000_000)
    item_category: Category | None = None
    specifications: str | None = Field(default=None, max_length=4000)
    manufacturer: str | None = Field(default=None, max_length=255)
    model: str | None = Field(default=None, max_length=255)
    unit: str | None = Field(default=None, max_length=30)
    unit_price: Price | None = None
    currency: Currency | None = None
    quantity_received: int | None = Field(default=None, ge=0, le=1_000_000)
    status: ItemStatus | None = None
    remarks: str | None = Field(default=None, max_length=2000)


# ---- PR / PO -----------------------------------------------------------------------------------
class PrCreate(In):
    subject: str = Field(min_length=1, max_length=255)
    pr_number: Number
    pr_date: date
    vendor_name: str | None = Field(default=None, max_length=255)
    price: Price | None = None
    currency: Currency | None = None
    remarks: str | None = Field(default=None, max_length=4000)
    raised_by_id: uuid.UUID | None = None
    items: list[ItemIn] = Field(default_factory=list, max_length=500)
    submit: bool = False


class PrUpdate(In):
    subject: str | None = Field(default=None, min_length=1, max_length=255)
    pr_number: Number | None = None
    pr_date: date | None = None
    vendor_name: str | None = Field(default=None, max_length=255)
    price: Price | None = None
    currency: Currency | None = None
    remarks: str | None = Field(default=None, max_length=4000)
    raised_by_id: uuid.UUID | None = None


class PoCreate(In):
    po_number: Number
    po_date: date
    vendor_name: str = Field(min_length=1, max_length=255)
    price: Price | None = None
    currency: Currency | None = None
    remarks: str | None = Field(default=None, max_length=4000)
    raised_by_id: uuid.UUID | None = None


class PoUpdate(In):
    po_number: Number | None = None
    po_date: date | None = None
    vendor_name: str | None = Field(default=None, min_length=1, max_length=255)
    price: Price | None = None
    currency: Currency | None = None
    remarks: str | None = Field(default=None, max_length=4000)
    raised_by_id: uuid.UUID | None = None


class StatusChange(In):
    status: str = Field(min_length=1, max_length=25)
    note: str | None = Field(default=None, max_length=1000)


class ConvertAssetsRequest(In):
    serial_numbers: list[Annotated[str, Field(min_length=1, max_length=255)]] | None = None
    asset_tag_prefix: str = Field(default="", max_length=50, pattern=r"^[A-Za-z0-9._\-]*$")


# ---- responses ---------------------------------------------------------------------------------
class ConvertAssetsResponse(BaseModel):
    pr_id: uuid.UUID
    po_id: uuid.UUID
    created_assets_count: int


class PersonOut(BaseModel):
    user_id: uuid.UUID
    name: str


class ItemOut(BaseModel):
    item_id: uuid.UUID
    line_no: int
    description: str
    item_category: str
    specifications: str | None
    manufacturer: str | None
    model: str | None
    quantity: int
    unit: str | None
    unit_price: OptMoney
    currency: str | None
    line_total: OptMoney
    quantity_received: int
    status: str
    remarks: str | None
    updated_at: datetime


class QuoteFileOut(BaseModel):
    file_id: str
    original_name: str
    content_type: str
    size_bytes: int
    uploaded_at: str


class PoOut(BaseModel):
    po_id: uuid.UUID
    po_number: str
    po_date: date
    status: str
    vendor_name: str
    price: OptMoney
    currency: str | None
    remarks: str | None
    raised_by_id: uuid.UUID | None
    raised_by_name: str | None
    converted_at: datetime | None
    created_at: datetime
    updated_at: datetime


class PrSummary(BaseModel):
    """Row of the main list: only the essentials (no prices)."""
    pr_id: uuid.UUID
    subject: str
    pr_number: str
    pr_date: date
    pr_status: str
    po_number: str | None
    po_status: str | None
    overall_status: str
    raised_by_name: str | None
    po_raised_by_name: str | None


class PrDetail(BaseModel):
    pr_id: uuid.UUID
    tenant_id: uuid.UUID
    subject: str
    pr_number: str
    pr_date: date
    status: str
    vendor_name: str | None
    vendor: str | None
    price: OptMoney
    currency: str | None
    items_total: OptMoney
    remarks: str | None
    raised_by_id: uuid.UUID | None
    raised_by_name: str | None
    overall_status: str
    po: PoOut | None
    items: list[ItemOut]
    quote_files: list[QuoteFileOut]
    next_pr_statuses: list[str]
    next_po_statuses: list[str]
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime


class PrPage(BaseModel):
    items: list[PrSummary]
    total: int
    page: int
    limit: int
    pages: int


class StatusSummary(BaseModel):
    pr: dict[str, int]
    po: dict[str, int]
    open_prs: int
    open_pos: int
    completed_pos: int


class AuditEntryOut(BaseModel):
    audit_id: uuid.UUID
    pr_id: uuid.UUID | None
    action: str
    target_type: str
    target_id: str | None
    actor_id: uuid.UUID | None
    actor_email: str | None
    details: dict[str, Any]
    source_ip: str | None = None
    user_agent: str | None = None
    correlation_id: str | None = None
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditEntryOut]
    total: int
    page: int
    limit: int
    pages: int
