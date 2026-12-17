from __future__ import annotations

import math
import re
import uuid
from datetime import date
from typing import Literal

from fastapi import Depends, File, Query, UploadFile
from fastapi.responses import FileResponse, Response
from tenant_auth import AuthContext, get_auth_context
from tenant_db import PageParams

from app.core.dependencies import workflow
from app.models.procurement_record import Requisition
from app.models.procurement_status import PO_TRANSITIONS, PR_TRANSITIONS, PoStatus, PrStatus
from app.schemas.procurement_dtos import (
    AuditEntryOut,
    AuditPage,
    ConvertAssetsRequest,
    ConvertAssetsResponse,
    ItemIn,
    ItemOut,
    ItemUpdate,
    PersonOut,
    PoCreate,
    PoOut,
    PoUpdate,
    PrCreate,
    PrDetail,
    PrPage,
    PrSummary,
    PrUpdate,
    QuoteFileOut,
    StatusChange,
    StatusSummary,
)
from app.services import reports
from app.services.procurement_workflow import Actor, ProcurementWorkflow

REPORT_LIMIT = 5000


def actor(ctx: AuthContext = Depends(get_auth_context)) -> Actor:
    return Actor(ctx.user_id, ctx.email, frozenset(ctx.permissions))


def _next(kind: str, current: str | None, who: Actor) -> list[str]:
    if current is None:
        return []
    table = PR_TRANSITIONS if kind == "pr" else PO_TRANSITIONS
    return [to.value for (frm, to), perm in table.items() if frm.value == current and who.can(perm)]


def _summary(r: Requisition) -> PrSummary:
    return PrSummary(pr_id=r.pr_id, subject=r.subject, pr_number=r.pr_number, pr_date=r.pr_date, pr_status=r.status,
                     po_number=r.po.po_number if r.po else None, po_status=r.po.status if r.po else None,
                     overall_status=r.overall_status.value, raised_by_name=r.raised_by_name,
                     po_raised_by_name=r.po.raised_by_name if r.po else None)


def _detail(r: Requisition, who: Actor) -> PrDetail:
    po = r.po
    return PrDetail(
        pr_id=r.pr_id, tenant_id=r.tenant_id, subject=r.subject, pr_number=r.pr_number, pr_date=r.pr_date,
        status=r.status, vendor_name=r.vendor_name, vendor=r.vendor, price=r.price, currency=r.currency,
        items_total=r.items_total, remarks=r.remarks, raised_by_id=r.raised_by_id, raised_by_name=r.raised_by_name,
        overall_status=r.overall_status.value,
        po=PoOut(po_id=po.po_id, po_number=po.po_number, po_date=po.po_date, status=po.status,
                 vendor_name=po.vendor_name, price=po.price, currency=po.currency, remarks=po.remarks,
                 raised_by_id=po.raised_by_id, raised_by_name=po.raised_by_name, converted_at=po.converted_at,
                 created_at=po.created_at, updated_at=po.updated_at) if po else None,
        items=[ItemOut(item_id=i.item_id, line_no=i.line_no, description=i.description,
                       item_category=i.item_category, specifications=i.specifications,
                       manufacturer=i.manufacturer, model=i.model, quantity=i.quantity, unit=i.unit,
                       unit_price=i.unit_price, currency=i.currency, line_total=i.line_total,
                       quantity_received=i.quantity_received, status=i.status, remarks=i.remarks,
                       updated_at=i.updated_at) for i in r.items],
        quote_files=[QuoteFileOut(**{k: f[k] for k in QuoteFileOut.model_fields}) for f in r.quote_files],
        next_pr_statuses=[s for s in _next("pr", r.status, who)
                          if not (s == PrStatus.CANCELLED and po and po.status != PoStatus.CANCELLED)],
        next_po_statuses=_next("po", po.status if po else None, who),
        created_by=r.created_by, created_at=r.created_at, updated_at=r.updated_at)


def _changes(body, *required: str) -> dict:
    changes = body.model_dump(exclude_unset=True)
    for key in required:  # a NOT NULL field sent empty means "leave as is"
        if key in changes and changes[key] is None:
            changes.pop(key)
    return changes


def _filters(q: str | None, pr_status: PrStatus | None, po_status: str | None, date_from: date | None,
             date_to: date | None) -> dict:
    return {"q": q, "pr_status": pr_status.value if pr_status else None, "po_status": po_status,
            "date_from": date_from, "date_to": date_to}


PoStatusFilter = Query(None, pattern="^(none|" + "|".join(s.value for s in PoStatus) + ")$")


# ---- requisitions ------------------------------------------------------------------------------
async def list_requisitions(q: str | None = Query(None, max_length=100), pr_status: PrStatus | None = None,
                            po_status: str | None = PoStatusFilter, date_from: date | None = None,
                            date_to: date | None = None, p: PageParams = Depends(),
                            ctx: AuthContext = Depends(get_auth_context),
                            uc: ProcurementWorkflow = Depends(workflow)) -> PrPage:
    items, total = await uc.list(ctx.tenant_id, p.offset, p.limit, _filters(q, pr_status, po_status, date_from,
                                                                              date_to))
    return PrPage(items=[_summary(i) for i in items], total=total, page=p.page, limit=p.limit,
                  pages=math.ceil(total / p.limit) if total else 0)


async def status_summary(ctx: AuthContext = Depends(get_auth_context),
                         uc: ProcurementWorkflow = Depends(workflow)) -> StatusSummary:
    return StatusSummary(**await uc.summary(ctx.tenant_id))


async def create_requisition(body: PrCreate, ctx: AuthContext = Depends(get_auth_context),
                             who: Actor = Depends(actor), uc: ProcurementWorkflow = Depends(workflow)) -> PrDetail:
    data = body.model_dump()
    return _detail(await uc.create_pr(ctx.tenant_id, data, who), who)


async def get_requisition(pr_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                          who: Actor = Depends(actor), uc: ProcurementWorkflow = Depends(workflow)) -> PrDetail:
    return _detail(await uc.get(ctx.tenant_id, pr_id), who)


async def update_requisition(pr_id: uuid.UUID, body: PrUpdate, ctx: AuthContext = Depends(get_auth_context),
                             who: Actor = Depends(actor), uc: ProcurementWorkflow = Depends(workflow)) -> PrDetail:
    changes = _changes(body, "subject", "pr_number", "pr_date")
    return _detail(await uc.update_pr(ctx.tenant_id, pr_id, changes, who), who)


async def change_requisition_status(pr_id: uuid.UUID, body: StatusChange,
                                    ctx: AuthContext = Depends(get_auth_context), who: Actor = Depends(actor),
                                    uc: ProcurementWorkflow = Depends(workflow)) -> PrDetail:
    return _detail(await uc.change_pr_status(ctx.tenant_id, pr_id, body.status, body.note, who), who)


# ---- purchase order ----------------------------------------------------------------------------
async def create_purchase_order(pr_id: uuid.UUID, body: PoCreate, ctx: AuthContext = Depends(get_auth_context),
                                who: Actor = Depends(actor),
                                uc: ProcurementWorkflow = Depends(workflow)) -> PrDetail:
    return _detail(await uc.create_po(ctx.tenant_id, pr_id, body.model_dump(), who), who)


async def update_purchase_order(pr_id: uuid.UUID, body: PoUpdate, ctx: AuthContext = Depends(get_auth_context),
                                who: Actor = Depends(actor),
                                uc: ProcurementWorkflow = Depends(workflow)) -> PrDetail:
    changes = _changes(body, "po_number", "po_date", "vendor_name")
    return _detail(await uc.update_po(ctx.tenant_id, pr_id, changes, who), who)


async def change_purchase_order_status(pr_id: uuid.UUID, body: StatusChange,
                                       ctx: AuthContext = Depends(get_auth_context), who: Actor = Depends(actor),
                                       uc: ProcurementWorkflow = Depends(workflow)) -> PrDetail:
    return _detail(await uc.change_po_status(ctx.tenant_id, pr_id, body.status, body.note, who), who)


# ---- items -------------------------------------------------------------------------------------
async def add_item(pr_id: uuid.UUID, body: ItemIn, ctx: AuthContext = Depends(get_auth_context),
                   who: Actor = Depends(actor), uc: ProcurementWorkflow = Depends(workflow)) -> PrDetail:
    record, _ = await uc.add_item(ctx.tenant_id, pr_id, body.model_dump(), who)
    return _detail(record, who)


async def update_item(pr_id: uuid.UUID, item_id: uuid.UUID, body: ItemUpdate,
                      ctx: AuthContext = Depends(get_auth_context), who: Actor = Depends(actor),
                      uc: ProcurementWorkflow = Depends(workflow)) -> PrDetail:
    changes = _changes(body, "description", "quantity", "item_category", "quantity_received", "status")
    if "status" in changes:
        changes["status"] = changes["status"].value
    record, _ = await uc.update_item(ctx.tenant_id, pr_id, item_id, changes, who)
    return _detail(record, who)


# ---- people, audit -----------------------------------------------------------------------------
async def list_people(q: str | None = Query(None, max_length=100), ctx: AuthContext = Depends(get_auth_context),
                      uc: ProcurementWorkflow = Depends(workflow)) -> list[PersonOut]:
    return [PersonOut(user_id=p.user_id, name=p.name or "") for p in await uc.list_people(ctx.tenant_id, q)]


def _audit_page(rows, total, p: PageParams) -> AuditPage:
    return AuditPage(items=[AuditEntryOut(**r) for r in rows], total=total, page=p.page, limit=p.limit,
                     pages=math.ceil(total / p.limit) if total else 0)


async def requisition_audit(pr_id: uuid.UUID, p: PageParams = Depends(), ctx: AuthContext = Depends(get_auth_context),
                            uc: ProcurementWorkflow = Depends(workflow)) -> AuditPage:
    rows, total = await uc.audit_log(ctx.tenant_id, pr_id, p.offset, p.limit)
    return _audit_page(rows, total, p)


async def procurement_audit(p: PageParams = Depends(), ctx: AuthContext = Depends(get_auth_context),
                            uc: ProcurementWorkflow = Depends(workflow)) -> AuditPage:
    rows, total = await uc.audit_log(ctx.tenant_id, None, p.offset, p.limit)
    return _audit_page(rows, total, p)


# ---- reports -----------------------------------------------------------------------------------
def _download(data: bytes, fmt: str, name: str) -> Response:
    return Response(data, media_type=reports.MEDIA[fmt],
                    headers={"Content-Disposition": f'attachment; filename="{name}.{fmt}"',
                             "Cache-Control": "no-store"})


async def export_report(kind: Literal["summary", "detailed"], format: Literal["xlsx", "pdf"] = "xlsx",
                        q: str | None = Query(None, max_length=100), pr_status: PrStatus | None = None,
                        po_status: str | None = PoStatusFilter, date_from: date | None = None,
                        date_to: date | None = None, ctx: AuthContext = Depends(get_auth_context),
                        who: Actor = Depends(actor), uc: ProcurementWorkflow = Depends(workflow)) -> Response:
    records, _ = await uc.list(ctx.tenant_id, 0, REPORT_LIMIT, _filters(q, pr_status, po_status, date_from, date_to),
                               with_items=kind == "detailed")
    data = reports.render(records, kind, format, ctx.tenant_slug)
    await uc.record_export(ctx.tenant_id, who, kind, format, len(records))
    return _download(data, format, f"pr-po-{kind}-{date.today().isoformat()}")


async def export_requisition(pr_id: uuid.UUID, format: Literal["xlsx", "pdf"] = "pdf",
                             ctx: AuthContext = Depends(get_auth_context), who: Actor = Depends(actor),
                             uc: ProcurementWorkflow = Depends(workflow)) -> Response:
    record = await uc.get(ctx.tenant_id, pr_id)
    data = reports.render([record], "detailed", format, ctx.tenant_slug)
    await uc.record_export(ctx.tenant_id, who, "record", format, 1, record)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", record.pr_number).strip("-") or "record"
    return _download(data, format, f"{safe}-details")


# ---- quotes, conversion ------------------------------------------------------------------------
async def upload_quote(pr_id: uuid.UUID, file: UploadFile = File(...), ctx: AuthContext = Depends(get_auth_context),
                       who: Actor = Depends(actor), uc: ProcurementWorkflow = Depends(workflow)) -> QuoteFileOut:
    data = await file.read(uc.max_upload_bytes + 1)
    meta = await uc.upload_quote(ctx.tenant_id, pr_id, file.filename, data, who)
    return QuoteFileOut(**{k: meta[k] for k in QuoteFileOut.model_fields})


async def download_quote(pr_id: uuid.UUID, file_id: str, ctx: AuthContext = Depends(get_auth_context),
                         uc: ProcurementWorkflow = Depends(workflow)) -> FileResponse:
    path, meta = await uc.quote_file(ctx.tenant_id, pr_id, file_id)
    return FileResponse(path, media_type=meta["content_type"], filename=meta["original_name"])


async def convert_assets(pr_id: uuid.UUID, body: ConvertAssetsRequest, ctx: AuthContext = Depends(get_auth_context),
                         who: Actor = Depends(actor), uc: ProcurementWorkflow = Depends(workflow)) -> ConvertAssetsResponse:
    record, count = await uc.convert_to_assets(ctx.tenant_id, pr_id, body.serial_numbers, body.asset_tag_prefix, who)
    return ConvertAssetsResponse(pr_id=record.pr_id, po_id=record.po.po_id, created_assets_count=count)
