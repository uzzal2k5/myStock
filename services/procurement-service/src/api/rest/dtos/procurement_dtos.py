"""DTOs for /api/v1/procurement (API ICD section 5)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer
from typing_extensions import Annotated

from ....domain.value_objects.procurement_status import ProcurementStatus, RecordType

Money = Annotated[Decimal, PlainSerializer(lambda v: f"{v:.2f}", return_type=str)]
Category = Literal["laptop", "desktop", "server", "switch", "router", "firewall", "storage", "peripheral",
                   "mobile", "other", "software", "service"]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LineItemIn(In):
    item_category: Category
    manufacturer: str | None = Field(default=None, max_length=255)
    model: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=1000)
    quantity: int = Field(gt=0, le=10_000)
    unit_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class RecordCreate(In):
    record_type: RecordType
    reference_number: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._/\-]+$")
    vendor_name: str = Field(min_length=1, max_length=255)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    status: Literal["draft", "approved"] = "draft"
    notes: str | None = Field(default=None, max_length=4000)
    line_items: list[LineItemIn] = Field(min_length=1, max_length=500)


class RecordUpdate(In):
    vendor_name: str | None = Field(default=None, min_length=1, max_length=255)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    notes: str | None = Field(default=None, max_length=4000)
    line_items: list[LineItemIn] | None = Field(default=None, min_length=1, max_length=500)


class StatusUpdate(In):
    status: ProcurementStatus
    note: str | None = Field(default=None, max_length=1000)


class ConvertAssetsRequest(In):
    serial_numbers: list[Annotated[str, Field(min_length=1, max_length=255)]] | None = None
    asset_tag_prefix: str = Field(default="", max_length=50, pattern=r"^[A-Za-z0-9._\-]*$")


class ConvertAssetsResponse(BaseModel):
    po_id: uuid.UUID
    created_assets_count: int


class LineItemOut(BaseModel):
    item_category: str
    manufacturer: str | None
    model: str | None
    description: str | None
    quantity: int
    unit_price: Money
    subtotal: Money


class QuoteFileOut(BaseModel):
    file_id: str
    original_name: str
    content_type: str
    size_bytes: int
    uploaded_at: str


class RecordResponse(BaseModel):
    pr_po_id: uuid.UUID
    tenant_id: uuid.UUID
    record_type: str
    reference_number: str
    vendor_name: str
    total_amount: Money
    currency: str
    status: str
    notes: str | None
    line_items: list[LineItemOut]
    quote_files: list[QuoteFileOut]
    status_history: list[dict[str, Any]]
    converted_at: datetime | None
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime


class RecordPage(BaseModel):
    items: list[RecordResponse]
    total: int
    page: int
    limit: int
    pages: int
