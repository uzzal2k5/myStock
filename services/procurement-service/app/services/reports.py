"""PR/PO reports as Excel (.xlsx, openpyxl) and PDF (reportlab), built server-side.

* summary  : one row per PR/PO (no prices in the on-screen list, but the report carries them)
* detailed : the summary plus every item, and for PDF one section per PR/PO
"""

from __future__ import annotations

import io
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Iterable

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.models.procurement_record import Requisition

STATUS_LABELS = {
    "draft": "Draft", "submitted": "Submitted", "under_review": "Under Review", "approved": "Approved",
    "rejected": "Rejected", "cancelled": "Cancelled", "po_issued": "PO Issued",
    "partially_delivered": "Partially Delivered", "completed": "Completed", "pending": "Pending",
    "ordered": "Ordered", "delivered": "Delivered",
    "pr_draft": "PR draft", "pr_pending_approval": "PR awaiting approval", "awaiting_po": "Approved, awaiting PO",
    "po_draft": "PO draft", "po_pending_approval": "PO awaiting approval", "ready_to_issue": "PO approved, ready to issue",
}

SUMMARY_COLUMNS = ["Subject", "PR Number", "PR Raising Date", "PR Status", "PR Raised By", "PO Number",
                   "PO Raising Date", "PO Status", "PO Raised By", "Vendor", "Overall Status", "Price", "Currency",
                   "Items", "Remarks"]
ITEM_COLUMNS = ["PR Number", "PO Number", "Line", "Description", "Category", "Specifications", "Quantity", "Unit",
                "Unit Price", "Currency", "Line Total", "Received", "Item Status", "Item Remarks"]

MEDIA = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf": "application/pdf"}


def label(status: str | None) -> str:
    return STATUS_LABELS.get(status or "", status or "")


def _money(v: Decimal | None) -> str:
    return "" if v is None else f"{v:,.2f}"


def _d(v: date | None) -> str:
    return v.isoformat() if v else ""


def summary_row(r: Requisition) -> list[Any]:
    po = r.po
    price = po.price if po and po.price is not None else r.price
    currency = (po.currency if po and po.currency else None) or r.currency
    return [r.subject, r.pr_number, r.pr_date, label(r.status), r.raised_by_name or "",
            po.po_number if po else "", po.po_date if po else None, label(po.status) if po else "",
            (po.raised_by_name or "") if po else "", r.vendor or "", label(r.overall_status.value),
            price, currency or "", len(r.items), "\n".join(filter(None, [r.remarks, po.remarks if po else None]))]


def item_rows(r: Requisition) -> Iterable[list[Any]]:
    for i in r.items:
        yield [r.pr_number, r.po.po_number if r.po else "", i.line_no, i.description, i.item_category,
               i.specifications or "", i.quantity, i.unit or "", i.unit_price, i.currency or "", i.line_total,
               i.quantity_received, label(i.status), i.remarks or ""]


# ---- Excel -------------------------------------------------------------------------------------
_HEAD_FILL = PatternFill("solid", fgColor="1F2A44")
_HEAD_FONT = Font(bold=True, color="FFFFFF")


def _sheet(wb: Workbook, title: str, columns: list[str], rows: Iterable[list[Any]], *, first: bool = False):
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    ws.append(columns)
    for cell in ws[1]:
        cell.fill, cell.font = _HEAD_FILL, _HEAD_FONT
        cell.alignment = Alignment(vertical="center")
    widths = [len(c) + 2 for c in columns]
    for row in rows:
        ws.append([float(v) if isinstance(v, Decimal) else v for v in row])
        for idx, v in enumerate(row):
            widths[idx] = min(max(widths[idx], len(str(v or "")) + 2), 60)
    for idx, col in enumerate(columns, start=1):
        letter = get_column_letter(idx)
        ws.column_dimensions[letter].width = widths[idx - 1]
        if col.endswith("Date"):
            for cell in ws[letter][1:]:
                cell.number_format = "yyyy-mm-dd"
        if col in ("Price", "Unit Price", "Line Total"):
            for cell in ws[letter][1:]:
                cell.number_format = "#,##0.00"
        if col in ("Remarks", "Item Remarks", "Specifications", "Description", "Subject"):
            for cell in ws[letter][1:]:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def to_xlsx(records: list[Requisition], kind: str, tenant: str | None) -> bytes:
    wb = Workbook()
    _sheet(wb, "PR-PO Summary", SUMMARY_COLUMNS, (summary_row(r) for r in records), first=True)
    if kind == "detailed":
        _sheet(wb, "Items", ITEM_COLUMNS, (row for r in records for row in item_rows(r)))
    wb.properties.title = f"PR/PO {kind} report"
    wb.properties.creator = f"myStock{f' · {tenant}' if tenant else ''}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---- PDF ---------------------------------------------------------------------------------------
def _styles():
    base = getSampleStyleSheet()
    cell = ParagraphStyle("cell", parent=base["BodyText"], fontSize=7.5, leading=9, alignment=TA_LEFT)
    head = ParagraphStyle("head", parent=cell, textColor=colors.white, fontName="Helvetica-Bold")
    return base, cell, head


def _p(text: Any, style) -> Paragraph:
    s = "" if text is None else (_d(text) if isinstance(text, date) else str(text))
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>")
    return Paragraph(s, style)


_GRID = TableStyle([
    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F2A44")),
    ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#B8C0D0")),
    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2F4F8")]),
    ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
])


def _table(columns: list[str], rows: list[list[Any]], widths: list[float], cell, head) -> Table:
    data = [[_p(c, head) for c in columns]] + [[_p(_money(v) if isinstance(v, Decimal) else v, cell) for v in row]
                                               for row in rows]
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(_GRID)
    return t


def to_pdf(records: list[Requisition], kind: str, tenant: str | None) -> bytes:
    buf = io.BytesIO()
    page = landscape(A4)
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm,
                            bottomMargin=12 * mm, title=f"PR/PO {kind} report", author="myStock")
    base, cell, head = _styles()
    width = page[0] - 24 * mm
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    story: list[Any] = [Paragraph(f"PR/PO {'detailed' if kind == 'detailed' else 'summary'} report", base["Title"]),
                        Paragraph(f"{tenant + ' · ' if tenant else ''}{len(records)} record(s) · generated {stamp}",
                                  base["Normal"]), Spacer(1, 4 * mm)]
    cols = ["Subject", "PR Number", "PR Date", "PR Status", "PO Number", "PO Date", "PO Status", "Vendor",
            "Overall Status", "Price", "Remarks"]
    rows = []
    for r in records:
        s = summary_row(r)
        rows.append([s[0], s[1], s[2], s[3], s[5], s[6], s[7], s[9], s[10],
                     f"{_money(s[11])} {s[12]}".strip(), s[14]])
    fr = [0.15, 0.08, 0.07, 0.07, 0.08, 0.07, 0.08, 0.11, 0.1, 0.07, 0.12]
    story.append(_table(cols, rows, [width * f for f in fr], cell, head))
    if kind == "detailed":
        for r in records:
            story.extend(_detail_section(r, base, cell, head, width))
    doc.build(story)
    return buf.getvalue()


def _detail_section(r: Requisition, base, cell, head, width) -> list[Any]:
    po = r.po
    pairs = [("Subject", r.subject), ("PR Number", r.pr_number), ("PR Raising Date", r.pr_date),
             ("PR Status", label(r.status)), ("PR Raised By", r.raised_by_name),
             ("PO Number", po.po_number if po else "—"), ("PO Raising Date", po.po_date if po else "—"),
             ("PO Status", label(po.status) if po else "—"), ("PO Raised By", po.raised_by_name if po else "—"),
             ("Vendor Name", r.vendor or "—"), ("Overall Procurement Status", label(r.overall_status.value)),
             ("PR Price", f"{_money(r.price)} {r.currency or ''}".strip() or "—"),
             ("PO Price", (f"{_money(po.price)} {po.currency or ''}".strip() or "—") if po else "—"),
             ("PR Remarks", r.remarks or "—"), ("PO Remarks", (po.remarks or "—") if po else "—")]
    rows = [[_p(k, head), _p(v, cell), _p(k2, head), _p(v2, cell)]
            for (k, v), (k2, v2) in zip(pairs[0::2], pairs[1::2] + [("", "")])]
    info = Table(rows, colWidths=[width * 0.16, width * 0.34, width * 0.16, width * 0.34])
    info.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#1F2A44")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#1F2A44")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#B8C0D0")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    out: list[Any] = [Spacer(1, 6 * mm),
                      KeepTogether([Paragraph(f"{r.pr_number}{' / ' + po.po_number if po else ''} — {r.subject}",
                                              base["Heading3"]), info])]
    if r.items:
        cols = ["Line", "Description", "Category", "Specifications", "Qty", "Unit", "Unit Price", "Line Total",
                "Received", "Status", "Remarks"]
        rows2 = [[i.line_no, i.description, i.item_category, i.specifications, i.quantity, i.unit,
                  f"{_money(i.unit_price)} {i.currency or ''}".strip(), _money(i.line_total), i.quantity_received,
                  label(i.status), i.remarks] for i in r.items]
        fr = [0.04, 0.2, 0.07, 0.2, 0.05, 0.05, 0.09, 0.08, 0.06, 0.07, 0.09]
        out += [Spacer(1, 2 * mm), _table(cols, rows2, [width * f for f in fr], cell, head)]
    else:
        out.append(Paragraph("No items recorded.", cell))
    return out


def render(records: list[Requisition], kind: str, fmt: str, tenant: str | None) -> bytes:
    return to_xlsx(records, kind, tenant) if fmt == "xlsx" else to_pdf(records, kind, tenant)
