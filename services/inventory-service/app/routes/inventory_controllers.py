"""HTTP handlers for /api/v1/inventory."""

from __future__ import annotations

import math
import uuid
from typing import Any

from fastapi import Depends, Query, Response
from tenant_auth import AuthContext, get_auth_context, internal_tenant_id
from tenant_db import PageParams

from app.services.secret_cipher import SecretCipher
from app.services.asset_crud import AssetCrud
from app.services.expiry_report import ExpiryReport
from app.services.inventory_analytics import InventoryAnalytics
from app.services.hardware_lifecycle import HardwareLifecycle
from app.services.reconcile_counters import ReconcileCounters
from app.models.assets import LicenseSubscription
from app.models.asset_enums import (
    HardwareCategory,
    HardwareStatus,
    LicenseItemType,
    RecordType,
    VmStatus,
)
from app.schemas.inventory_dtos import (
    AnalyticsResponse,
    AssignmentResponse,
    BulkHardwareRequest,
    BulkHardwareResponse,
    DomainCertCreate,
    DomainCertResponse,
    DomainCertUpdate,
    ExpiringItemResponse,
    ExpiringResponse,
    HardwareAssignRequest,
    HardwareCreate,
    HardwareResponse,
    HardwareUpdate,
    LicenseCreate,
    LicenseResponse,
    LicenseUpdate,
    VmCreate,
    VmResponse,
    VmOsOptionsResponse,
    VmOsOptionsUpdate,
    VmUpdate,
)
from app.services.vm_os_catalog import VmOsCatalog
from app.core.dependencies import (
    analytics,
    cipher,
    domain_crud,
    expiry_report,
    hardware_crud,
    hardware_lifecycle,
    license_crud,
    reconcile,
    vm_crud,
    vm_os_catalog,
)

Q = Query(None, max_length=100, description="Case-insensitive substring search")


def _page(items: list[Any], total: int, p: PageParams) -> dict:
    return {"items": items, "total": total, "page": p.page, "limit": p.limit,
            "pages": math.ceil(total / p.limit) if total else 0}


def _dump(body, *, partial: bool) -> dict:
    data = body.model_dump(exclude_unset=partial, mode="python")
    if data.get("ip_address") is not None:
        data["ip_address"] = str(data["ip_address"])
    for key in ("status", "category", "item_type", "billing_cycle", "record_type", "edr_status", "av_status"):
        if data.get(key) is not None:
            data[key] = str(getattr(data[key], "value", data[key]))
    return data


# ---------------- VMs ----------------
async def list_vms(q: str | None = Q, status: VmStatus | None = None, host_node: str | None = None,
                   p: PageParams = Depends(), ctx: AuthContext = Depends(get_auth_context),
                   uc: AssetCrud = Depends(vm_crud)) -> dict:
    items, total = await uc.list(ctx.tenant_id, p.offset, p.limit,
                                 {"status": status.value if status else None, "host_node": host_node}, q)
    return _page([VmResponse.model_validate(i) for i in items], total, p)


async def create_vm(body: VmCreate, ctx: AuthContext = Depends(get_auth_context),
                    uc: AssetCrud = Depends(vm_crud)) -> VmResponse:
    return VmResponse.model_validate(await uc.create(ctx.tenant_id, _dump(body, partial=False)))


async def get_vm(vm_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                 uc: AssetCrud = Depends(vm_crud)) -> VmResponse:
    return VmResponse.model_validate(await uc.get(ctx.tenant_id, vm_id))


async def update_vm(vm_id: uuid.UUID, body: VmUpdate, ctx: AuthContext = Depends(get_auth_context),
                    uc: AssetCrud = Depends(vm_crud)) -> VmResponse:
    return VmResponse.model_validate(await uc.update(ctx.tenant_id, vm_id, _dump(body, partial=True)))


async def delete_vm(vm_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                    uc: AssetCrud = Depends(vm_crud)) -> Response:
    await uc.delete(ctx.tenant_id, vm_id)
    return Response(status_code=204)


async def get_vm_os_options(ctx: AuthContext = Depends(get_auth_context),
                            uc: VmOsCatalog = Depends(vm_os_catalog)) -> VmOsOptionsResponse:
    opts = await uc.get(ctx.tenant_id)
    return VmOsOptionsResponse(items=opts.items, is_default=opts.is_default)


async def put_vm_os_options(body: VmOsOptionsUpdate, ctx: AuthContext = Depends(get_auth_context),
                            uc: VmOsCatalog = Depends(vm_os_catalog)) -> VmOsOptionsResponse:
    opts = await uc.replace(ctx.tenant_id, body.items)
    return VmOsOptionsResponse(items=opts.items, is_default=opts.is_default)


# ---------------- Hardware & laptops ----------------
async def list_hardware(q: str | None = Q, category: HardwareCategory | None = None,
                        status: HardwareStatus | None = None, assigned_user_id: uuid.UUID | None = None,
                        p: PageParams = Depends(), ctx: AuthContext = Depends(get_auth_context),
                        uc: AssetCrud = Depends(hardware_crud)) -> dict:
    filters = {"category": category.value if category else None, "status": status.value if status else None,
               "assigned_user_id": assigned_user_id}
    items, total = await uc.list(ctx.tenant_id, p.offset, p.limit, filters, q)
    return _page([HardwareResponse.model_validate(i) for i in items], total, p)


async def create_hardware(body: HardwareCreate, ctx: AuthContext = Depends(get_auth_context),
                          uc: AssetCrud = Depends(hardware_crud)) -> HardwareResponse:
    return HardwareResponse.model_validate(await uc.create(ctx.tenant_id, _dump(body, partial=False)))


async def get_hardware(hardware_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                       uc: AssetCrud = Depends(hardware_crud)) -> HardwareResponse:
    return HardwareResponse.model_validate(await uc.get(ctx.tenant_id, hardware_id))


async def update_hardware(hardware_id: uuid.UUID, body: HardwareUpdate,
                          ctx: AuthContext = Depends(get_auth_context),
                          uc: AssetCrud = Depends(hardware_crud)) -> HardwareResponse:
    return HardwareResponse.model_validate(await uc.update(ctx.tenant_id, hardware_id, _dump(body, partial=True)))


async def delete_hardware(hardware_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                          uc: AssetCrud = Depends(hardware_crud)) -> Response:
    await uc.delete(ctx.tenant_id, hardware_id)
    return Response(status_code=204)


async def assign_hardware(hardware_id: uuid.UUID, body: HardwareAssignRequest,
                          ctx: AuthContext = Depends(get_auth_context),
                          uc: HardwareLifecycle = Depends(hardware_lifecycle)) -> HardwareResponse:
    asset = await uc.assign(ctx.tenant_id, hardware_id, body.assigned_user_id, ctx.user_id, body.notes)
    return HardwareResponse.model_validate(asset)


async def hardware_history(hardware_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                           uc: HardwareLifecycle = Depends(hardware_lifecycle)) -> list[AssignmentResponse]:
    return [AssignmentResponse.model_validate(h) for h in await uc.history(ctx.tenant_id, hardware_id)]


# ---------------- Licenses & subscriptions ----------------
def _license_out(item: LicenseSubscription) -> LicenseResponse:
    data = {k: getattr(item, k) for k in LicenseResponse.model_fields if hasattr(item, k)}
    data["has_license_key"] = bool(item.license_key_encrypted)
    data["available_seats"] = item.available_seats
    return LicenseResponse(**data)


def _license_data(body, cipher_: SecretCipher, *, partial: bool) -> dict:
    data = _dump(body, partial=partial)
    if "license_key" in data:
        key = data.pop("license_key")
        data["license_key_encrypted"] = cipher_.encrypt(key) if key else None
    return data


async def list_licenses(q: str | None = Q, item_type: LicenseItemType | None = None, vendor: str | None = None,
                        p: PageParams = Depends(), ctx: AuthContext = Depends(get_auth_context),
                        uc: AssetCrud = Depends(license_crud)) -> dict:
    items, total = await uc.list(ctx.tenant_id, p.offset, p.limit,
                                 {"item_type": item_type.value if item_type else None, "vendor": vendor}, q)
    return _page([_license_out(i) for i in items], total, p)


async def create_license(body: LicenseCreate, ctx: AuthContext = Depends(get_auth_context),
                         uc: AssetCrud = Depends(license_crud),
                         cipher_: SecretCipher = Depends(cipher)) -> LicenseResponse:
    return _license_out(await uc.create(ctx.tenant_id, _license_data(body, cipher_, partial=False)))


async def get_license(item_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                      uc: AssetCrud = Depends(license_crud)) -> LicenseResponse:
    return _license_out(await uc.get(ctx.tenant_id, item_id))


async def update_license(item_id: uuid.UUID, body: LicenseUpdate, ctx: AuthContext = Depends(get_auth_context),
                         uc: AssetCrud = Depends(license_crud),
                         cipher_: SecretCipher = Depends(cipher)) -> LicenseResponse:
    return _license_out(await uc.update(ctx.tenant_id, item_id, _license_data(body, cipher_, partial=True)))


async def delete_license(item_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                         uc: AssetCrud = Depends(license_crud)) -> Response:
    await uc.delete(ctx.tenant_id, item_id)
    return Response(status_code=204)


# ---------------- Domains & certificates ----------------
async def list_domains(q: str | None = Q, record_type: RecordType | None = None, p: PageParams = Depends(),
                       ctx: AuthContext = Depends(get_auth_context), uc: AssetCrud = Depends(domain_crud)) -> dict:
    items, total = await uc.list(ctx.tenant_id, p.offset, p.limit,
                                 {"record_type": record_type.value if record_type else None}, q)
    return _page([DomainCertResponse.model_validate(i) for i in items], total, p)


async def create_domain(body: DomainCertCreate, ctx: AuthContext = Depends(get_auth_context),
                        uc: AssetCrud = Depends(domain_crud)) -> DomainCertResponse:
    return DomainCertResponse.model_validate(await uc.create(ctx.tenant_id, _dump(body, partial=False)))


async def get_domain(record_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                     uc: AssetCrud = Depends(domain_crud)) -> DomainCertResponse:
    return DomainCertResponse.model_validate(await uc.get(ctx.tenant_id, record_id))


async def update_domain(record_id: uuid.UUID, body: DomainCertUpdate, ctx: AuthContext = Depends(get_auth_context),
                        uc: AssetCrud = Depends(domain_crud)) -> DomainCertResponse:
    return DomainCertResponse.model_validate(await uc.update(ctx.tenant_id, record_id, _dump(body, partial=True)))


async def delete_domain(record_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                        uc: AssetCrud = Depends(domain_crud)) -> Response:
    await uc.delete(ctx.tenant_id, record_id)
    return Response(status_code=204)


# ---------------- Expiring ----------------
async def expiring(days: int = Query(30, ge=1, le=3650), ctx: AuthContext = Depends(get_auth_context),
                   uc: ExpiryReport = Depends(expiry_report)) -> ExpiringResponse:
    items = await uc.execute(ctx.tenant_id, days)
    return ExpiringResponse(days=days, total=len(items),
                            items=[ExpiringItemResponse.model_validate(i) for i in items])


# ---------------- Dashboard analytics ----------------
async def dashboard_analytics(months: int = Query(12, ge=1, le=24), activity_days: int = Query(30, ge=7, le=90),
                              ctx: AuthContext = Depends(get_auth_context),
                              uc: InventoryAnalytics = Depends(analytics)) -> AnalyticsResponse:
    data = await uc.execute(ctx.tenant_id, months=months, activity_days=activity_days)
    return AnalyticsResponse.model_validate(data)


# ---------------- Internal ----------------
async def internal_expiring(days: int = Query(30, ge=1, le=3650),
                            tenant_id: uuid.UUID = Depends(internal_tenant_id),
                            uc: ExpiryReport = Depends(expiry_report)) -> ExpiringResponse:
    items = await uc.execute(tenant_id, days)
    return ExpiringResponse(days=days, total=len(items),
                            items=[ExpiringItemResponse.model_validate(i) for i in items])


async def internal_bulk_hardware(body: BulkHardwareRequest, tenant_id: uuid.UUID = Depends(internal_tenant_id),
                                 uc: HardwareLifecycle = Depends(hardware_lifecycle)) -> BulkHardwareResponse:
    items = [_dump(i, partial=False) for i in body.items]
    created = await uc.provision_from_po(tenant_id, body.po_id, items)
    return BulkHardwareResponse(po_id=body.po_id, created_assets_count=len(created),
                                hardware_ids=[a.hardware_id for a in created])


async def internal_reconcile(tenant_id: uuid.UUID = Depends(internal_tenant_id),
                             uc: ReconcileCounters = Depends(reconcile)) -> dict[str, int]:
    return await uc.execute(tenant_id)
