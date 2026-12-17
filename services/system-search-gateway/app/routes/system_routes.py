from fastapi import APIRouter, Depends
from tenant_auth import require_authenticated, require_internal_service, require_permission, require_tenant_admin

from app.routes import system_controllers as c
from app.schemas.system_dtos import (
    ConfigAuditPage,
    IntegrationSaveResponse,
    IntegrationsResponse,
    IntegrationTestResult,
    InternalSettings,
    MySmtpResponse,
    SearchResponse,
    SettingResponse,
    SettingsList,
)

router = APIRouter(prefix="/api/v1/system", tags=["system"])

router.add_api_route("/settings", c.list_settings, methods=["GET"], response_model=SettingsList,
                     dependencies=[Depends(require_permission("settings", "read"))])
# Whole-form save. AD/LDAP/SSO/SMTP/IMAP additionally require a Tenant Administrator (checked in the use case).
router.add_api_route("/settings/{category}", c.update_category, methods=["PUT"], response_model=SettingsList,
                     dependencies=[Depends(require_permission("settings", "write"))])
router.add_api_route("/settings/{category}/{key}", c.upsert_setting, methods=["PUT"], response_model=SettingResponse,
                     dependencies=[Depends(require_permission("settings", "write"))])
router.add_api_route("/settings/{category}/{key}", c.delete_setting, methods=["DELETE"], status_code=204,
                     dependencies=[Depends(require_permission("settings", "write"))])
router.add_api_route("/audit", c.config_audit, methods=["GET"], response_model=ConfigAuditPage,
                     dependencies=[Depends(require_tenant_admin())])

# Meeting clients (Teams, Google Meet, Zoom, Slack, Calendar): Tenant Administrators only.
router.add_api_route("/integrations", c.list_integrations, methods=["GET"], response_model=IntegrationsResponse,
                     dependencies=[Depends(require_tenant_admin())])
router.add_api_route("/integrations/{key}/test", c.test_integration, methods=["POST"],
                     response_model=IntegrationTestResult, dependencies=[Depends(require_tenant_admin())])
# Saving with enabled=true runs the connection test first and enables only when it passes.
router.add_api_route("/integrations/{key}", c.save_integration, methods=["PUT"],
                     response_model=IntegrationSaveResponse, dependencies=[Depends(require_tenant_admin())])

# The signed-in user's own SMTP server (only when the tenant allows personal SMTP)
router.add_api_route("/me/smtp", c.get_my_smtp, methods=["GET"], response_model=MySmtpResponse,
                     dependencies=[Depends(require_authenticated)])
router.add_api_route("/me/smtp", c.put_my_smtp, methods=["PUT"], response_model=MySmtpResponse,
                     dependencies=[Depends(require_authenticated)])
router.add_api_route("/me/smtp", c.delete_my_smtp, methods=["DELETE"], status_code=204,
                     dependencies=[Depends(require_authenticated)])
router.add_api_route("/search", c.search, methods=["GET"], response_model=SearchResponse,
                     dependencies=[Depends(require_permission("inventory", "read"))])

internal_router = APIRouter(prefix="/internal/v1", tags=["internal"], include_in_schema=False,
                            dependencies=[Depends(require_internal_service)])
internal_router.add_api_route("/settings/{category}", c.internal_settings, methods=["GET"],
                              response_model=InternalSettings)
# Identity Service only: save a sign-in method (AD/LDAP/SSO) after validating and testing it.
internal_router.add_api_route("/settings/{category}", c.internal_save_signin, methods=["PUT"],
                              response_model=InternalSettings)

PUBLIC_PATHS: set[str] = set()
