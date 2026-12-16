from __future__ import annotations

import math
import uuid

from common_errors import PermissionDeniedError
from fastapi import Depends, File, Query, UploadFile
from fastapi.responses import FileResponse
from tenant_auth import AuthContext, get_auth_context, has_permission
from tenant_db import PageParams

from ....application.use_cases.procurement_workflow import ProcurementWorkflow
from ....domain.entities.procurement_record import ProcurementRecord
from ....domain.value_objects.procurement_status import ProcurementStatus, RecordType
from ..dtos.procurement_dtos import (
    ConvertAssetsRequest,
    ConvertAssetsResponse,
    LineItemOut,
    QuoteFileOut,
    RecordCreate,
    RecordPage,
    RecordResponse,
    RecordUpdate,
    StatusUpdate,
)
from ..middlewares.dependencies import workflow


def _out(r: ProcurementRecord) -> RecordResponse:
    return RecordResponse(
        pr_po_id=r.pr_po_id, tenant_id=r.tenant_id, record_type=r.record_type, reference_number=r.reference_number,
        vendor_name=r.vendor_name, total_amount=r.total_amount, currency=r.currency, status=r.status, notes=r.notes,
        line_items=[LineItemOut(**li.as_dict(), subtotal=li.subtotal) for li in r.line_items],
        quote_files=[QuoteFileOut(**{k: f[k] for k in QuoteFileOut.model_fields}) for f in r.quote_files],
        status_history=r.status_history, converted_at=r.converted_at, created_by=r.created_by,
        created_at=r.created_at, updated_at=r.updated_at)


def _line_items(items) -> list[dict]:
    return [li.model_dump(mode="json") for li in items]


async def list_records(q: str | None = Query(None, max_length=100), record_type: RecordType | None = None,
                       status: ProcurementStatus | None = None, p: PageParams = Depends(),
                       ctx: AuthContext = Depends(get_auth_context),
                       uc: ProcurementWorkflow = Depends(workflow)) -> RecordPage:
    items, total = await uc.list(ctx.tenant_id, p.offset, p.limit, {
        "q": q, "record_type": record_type.value if record_type else None, "status": status.value if status else None})
    return RecordPage(items=[_out(i) for i in items], total=total, page=p.page, limit=p.limit,
                      pages=math.ceil(total / p.limit) if total else 0)


async def create_record(body: RecordCreate, ctx: AuthContext = Depends(get_auth_context),
                        uc: ProcurementWorkflow = Depends(workflow)) -> RecordResponse:
    if body.status != "draft" and not has_permission(ctx.permissions, "procurement", "approve"):
        raise PermissionDeniedError("Access denied: creating a pre-approved record requires 'procurement:approve'")
    data = body.model_dump(mode="json")
    data["line_items"] = _line_items(body.line_items)
    return _out(await uc.create(ctx.tenant_id, data, ctx.user_id))


async def get_record(pr_po_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                     uc: ProcurementWorkflow = Depends(workflow)) -> RecordResponse:
    return _out(await uc.get(ctx.tenant_id, pr_po_id))


async def update_record(pr_po_id: uuid.UUID, body: RecordUpdate, ctx: AuthContext = Depends(get_auth_context),
                        uc: ProcurementWorkflow = Depends(workflow)) -> RecordResponse:
    changes = body.model_dump(exclude_unset=True, mode="json")
    if body.line_items is not None:
        changes["line_items"] = _line_items(body.line_items)
    return _out(await uc.edit(ctx.tenant_id, pr_po_id, changes))


async def update_status(pr_po_id: uuid.UUID, body: StatusUpdate, ctx: AuthContext = Depends(get_auth_context),
                        uc: ProcurementWorkflow = Depends(workflow)) -> RecordResponse:
    return _out(await uc.transition(ctx.tenant_id, pr_po_id, body.status.value, ctx.user_id, body.note))


async def upload_quote(pr_po_id: uuid.UUID, file: UploadFile = File(...), ctx: AuthContext = Depends(get_auth_context),
                       uc: ProcurementWorkflow = Depends(workflow)) -> QuoteFileOut:
    data = await file.read(uc.max_upload_bytes + 1)
    meta = await uc.upload_quote(ctx.tenant_id, pr_po_id, file.filename, data, ctx.user_id)
    return QuoteFileOut(**{k: meta[k] for k in QuoteFileOut.model_fields})


async def download_quote(pr_po_id: uuid.UUID, file_id: str, ctx: AuthContext = Depends(get_auth_context),
                         uc: ProcurementWorkflow = Depends(workflow)) -> FileResponse:
    path, meta = await uc.quote_file(ctx.tenant_id, pr_po_id, file_id)
    return FileResponse(path, media_type=meta["content_type"], filename=meta["original_name"])


async def convert_assets(pr_po_id: uuid.UUID, body: ConvertAssetsRequest, ctx: AuthContext = Depends(get_auth_context),
                         uc: ProcurementWorkflow = Depends(workflow)) -> ConvertAssetsResponse:
    record, count = await uc.convert_to_assets(ctx.tenant_id, pr_po_id, body.serial_numbers, body.asset_tag_prefix)
    return ConvertAssetsResponse(po_id=record.pr_po_id, created_assets_count=count)
