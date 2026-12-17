from fastapi import APIRouter, Depends
from tenant_auth import require_permission, require_tenant_admin

from app.routes import procurement_controllers as c
from app.schemas.procurement_dtos import (
    AuditPage,
    ConvertAssetsResponse,
    PersonOut,
    PrDetail,
    PrPage,
    QuoteFileOut,
    StatusSummary,
)

router = APIRouter(prefix="/api/v1/procurement", tags=["procurement"])
PR = "/requisitions/{pr_id}"


def perm(action: str) -> list:
    return [Depends(require_permission("procurement", action))]


def route(path: str, endpoint, method: str, action: str, **kw) -> None:
    router.add_api_route(path, endpoint, methods=[method], dependencies=perm(action), **kw)


# Status changes need 'read' here; the workflow then checks the permission each transition needs
# (write / review / approve, see app/models/procurement_status.py).
route("/requisitions", c.list_requisitions, "GET", "read", response_model=PrPage)
route("/requisitions", c.create_requisition, "POST", "write", status_code=201, response_model=PrDetail)
route("/status-summary", c.status_summary, "GET", "read", response_model=StatusSummary)
route(PR, c.get_requisition, "GET", "read", response_model=PrDetail)
route(PR, c.update_requisition, "PATCH", "write", response_model=PrDetail)
route(PR + "/status", c.change_requisition_status, "POST", "read", response_model=PrDetail)
route(PR + "/purchase-order", c.create_purchase_order, "POST", "write", status_code=201, response_model=PrDetail)
route(PR + "/purchase-order", c.update_purchase_order, "PATCH", "write", response_model=PrDetail)
route(PR + "/purchase-order/status", c.change_purchase_order_status, "POST", "read", response_model=PrDetail)
route(PR + "/items", c.add_item, "POST", "write", status_code=201, response_model=PrDetail)
route(PR + "/items/{item_id}", c.update_item, "PATCH", "write", response_model=PrDetail)
route(PR + "/audit", c.requisition_audit, "GET", "read", response_model=AuditPage)
route(PR + "/report", c.export_requisition, "GET", "read")
route("/reports/{kind}", c.export_report, "GET", "read")
route("/people", c.list_people, "GET", "write", response_model=list[PersonOut])
route(PR + "/upload-quote", c.upload_quote, "POST", "write", status_code=201, response_model=QuoteFileOut)
route(PR + "/quotes/{file_id}", c.download_quote, "GET", "read")
route(PR + "/convert-assets", c.convert_assets, "POST", "write", status_code=201,
      response_model=ConvertAssetsResponse)
# Procurement-wide audit trail, for the Settings audit log (Tenant Administrators).
router.add_api_route("/audit", c.procurement_audit, methods=["GET"], response_model=AuditPage,
                     dependencies=[Depends(require_tenant_admin())])

PUBLIC_PATHS: set[str] = set()
