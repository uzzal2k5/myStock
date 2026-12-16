from fastapi import APIRouter, Depends
from tenant_auth import require_permission

from app.routes import procurement_controllers as c
from app.schemas.procurement_dtos import ConvertAssetsResponse, QuoteFileOut, RecordPage, RecordResponse

router = APIRouter(prefix="/api/v1/procurement", tags=["procurement"])


def perm(action: str) -> list:
    return [Depends(require_permission("procurement", action))]


router.add_api_route("/records", c.list_records, methods=["GET"], response_model=RecordPage, dependencies=perm("read"))
router.add_api_route("/records", c.create_record, methods=["POST"], status_code=201, response_model=RecordResponse,
                     dependencies=perm("write"))
router.add_api_route("/records/{pr_po_id}", c.get_record, methods=["GET"], response_model=RecordResponse,
                     dependencies=perm("read"))
router.add_api_route("/records/{pr_po_id}", c.update_record, methods=["PATCH"], response_model=RecordResponse,
                     dependencies=perm("write"))
router.add_api_route("/records/{pr_po_id}/status", c.update_status, methods=["PATCH"], response_model=RecordResponse,
                     dependencies=perm("approve"))
router.add_api_route("/records/{pr_po_id}/upload-quote", c.upload_quote, methods=["POST"], status_code=201,
                     response_model=QuoteFileOut, dependencies=perm("write"))
router.add_api_route("/records/{pr_po_id}/quotes/{file_id}", c.download_quote, methods=["GET"],
                     dependencies=perm("read"))
router.add_api_route("/records/{pr_po_id}/convert-assets", c.convert_assets, methods=["POST"], status_code=201,
                     response_model=ConvertAssetsResponse, dependencies=perm("write"))

PUBLIC_PATHS: set[str] = set()
