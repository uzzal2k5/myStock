"""Route definitions for /api/v1/inventory and /internal/v1."""

from fastapi import APIRouter, Depends
from tenant_auth import require_internal_service, require_permission

from app.routes import inventory_controllers as c
from app.schemas.inventory_dtos import (
    AnalyticsResponse,
    AssignmentResponse,
    BulkHardwareResponse,
    DomainCertResponse,
    ExpiringResponse,
    HardwareResponse,
    LicenseResponse,
    Page,
    VmOsOptionsResponse,
    VmResponse,
)

router = APIRouter(prefix="/api/v1/inventory", tags=["inventory"])


def perm(module: str, action: str) -> list:
    return [Depends(require_permission(module, action))]


def crud(path: str, id_path: str, module: str, ctl: dict, model, *, delete_perm: bool = True) -> None:
    router.add_api_route(path, ctl["list"], methods=["GET"], response_model=Page[model],
                         dependencies=perm(module, "read"))
    router.add_api_route(path, ctl["create"], methods=["POST"], status_code=201, response_model=model,
                         dependencies=perm(module, "write"))
    router.add_api_route(id_path, ctl["get"], methods=["GET"], response_model=model,
                         dependencies=perm(module, "read"))
    router.add_api_route(id_path, ctl["update"], methods=["PATCH"], response_model=model,
                         dependencies=perm(module, "write"))
    router.add_api_route(id_path, ctl["delete"], methods=["DELETE"], status_code=204,
                         dependencies=perm(module, "delete"))


crud("/vms", "/vms/{vm_id}", "vm", {"list": c.list_vms, "create": c.create_vm, "get": c.get_vm,
                                     "update": c.update_vm, "delete": c.delete_vm}, VmResponse)
router.add_api_route("/vm-os-options", c.get_vm_os_options, methods=["GET"], response_model=VmOsOptionsResponse,
                     dependencies=perm("vm", "read"))
router.add_api_route("/vm-os-options", c.put_vm_os_options, methods=["PUT"], response_model=VmOsOptionsResponse,
                     dependencies=perm("settings", "write"))
crud("/hardware", "/hardware/{hardware_id}", "hardware",
     {"list": c.list_hardware, "create": c.create_hardware, "get": c.get_hardware,
      "update": c.update_hardware, "delete": c.delete_hardware}, HardwareResponse)
router.add_api_route("/hardware/{hardware_id}/assign", c.assign_hardware, methods=["PATCH"],
                     response_model=HardwareResponse, dependencies=perm("hardware", "write"))
router.add_api_route("/hardware/{hardware_id}/assignments", c.hardware_history, methods=["GET"],
                     response_model=list[AssignmentResponse], dependencies=perm("hardware", "read"))
crud("/licenses", "/licenses/{item_id}", "license",
     {"list": c.list_licenses, "create": c.create_license, "get": c.get_license,
      "update": c.update_license, "delete": c.delete_license}, LicenseResponse)
crud("/domains-certs", "/domains-certs/{record_id}", "domain",
     {"list": c.list_domains, "create": c.create_domain, "get": c.get_domain,
      "update": c.update_domain, "delete": c.delete_domain}, DomainCertResponse)
router.add_api_route("/expiring", c.expiring, methods=["GET"], response_model=ExpiringResponse,
                     dependencies=perm("inventory", "read"))
router.add_api_route("/analytics", c.dashboard_analytics, methods=["GET"], response_model=AnalyticsResponse,
                     dependencies=perm("inventory", "read"))

internal_router = APIRouter(prefix="/internal/v1", tags=["internal"], include_in_schema=False,
                            dependencies=[Depends(require_internal_service)])
internal_router.add_api_route("/expiring", c.internal_expiring, methods=["GET"], response_model=ExpiringResponse)
internal_router.add_api_route("/hardware/bulk", c.internal_bulk_hardware, methods=["POST"], status_code=201,
                              response_model=BulkHardwareResponse)
internal_router.add_api_route("/counters/reconcile", c.internal_reconcile, methods=["POST"])

PUBLIC_PATHS: set[str] = set()
