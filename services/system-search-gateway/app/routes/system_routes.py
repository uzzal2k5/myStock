from fastapi import APIRouter, Depends
from tenant_auth import require_internal_service, require_permission

from app.routes import system_controllers as c
from app.schemas.system_dtos import InternalSettings, SearchResponse, SettingResponse, SettingsList

router = APIRouter(prefix="/api/v1/system", tags=["system"])

router.add_api_route("/settings", c.list_settings, methods=["GET"], response_model=SettingsList,
                     dependencies=[Depends(require_permission("settings", "read"))])
router.add_api_route("/settings/{category}/{key}", c.upsert_setting, methods=["PUT"], response_model=SettingResponse,
                     dependencies=[Depends(require_permission("settings", "write"))])
router.add_api_route("/settings/{category}/{key}", c.delete_setting, methods=["DELETE"], status_code=204,
                     dependencies=[Depends(require_permission("settings", "write"))])
router.add_api_route("/search", c.search, methods=["GET"], response_model=SearchResponse,
                     dependencies=[Depends(require_permission("inventory", "read"))])

internal_router = APIRouter(prefix="/internal/v1", tags=["internal"], include_in_schema=False,
                            dependencies=[Depends(require_internal_service)])
internal_router.add_api_route("/settings/{category}", c.internal_settings, methods=["GET"],
                              response_model=InternalSettings)

PUBLIC_PATHS: set[str] = set()
